/* glbridge.c - guest side of the GL bridge. Becomes libGLESv2.so.2 INSTEAD of
 * glraster.c when the rig is run in bridge mode.
 *
 * It implements no rendering at all. Every GL call is serialised into a shared
 * memory ring (see padgl.h) and replayed by a native x86-64 helper on real
 * GLES, because guest ARM code under qemu-user cannot reach a GPU itself.
 *
 * The design rests on measurements, not hope:
 *   - the ONLY per-frame readbacks are glGetIntegerv(GL_BLEND_SRC/DST), which
 *     are shadowed locally here, so nothing blocks per frame
 *   - object names are allocated BY THE GUEST and mirrored on the host, so the
 *     glGen and glCreate calls need no round trip either
 *   - uniform locations are guest-assigned slot numbers; the host maps slot ->
 *     real location using the name registered once at glGetUniformLocation
 *
 * Anything not implemented must fail LOUDLY. A GL bridge that silently drops
 * calls produces a plausible-looking wrong picture, which is the same trap as
 * the shim that faked successful reads.
 */

#include "padgl.h"

extern void *memcpy(void *, const void *, unsigned long);
extern void *memset(void *, int, unsigned long);
extern unsigned long strlen(const char *);
extern int strcmp(const char *, const char *);
extern char *strstr(const char *, const char *);
extern int snprintf(char *, unsigned long, const char *, ...);
extern long write(int, const void *, unsigned long);
extern int open(const char *, int, ...);
extern int close(int);
extern char *getenv(const char *);
extern void *mmap(void *, unsigned long, int, int, int, long);
extern int usleep(unsigned int);
/* PAD-484: hwshim.so's wall-clock sleep. Every wait in this file is for the
 * HOST (ring space, a frame acknowledged), so it stays on the wall clock when
 * the game's runs faster - else the 10 s "host stalled" limit below would be
 * 1.25 s at 8x. Weak: without the shim, usleep is the wall clock anyway. */
extern void pad_real_sleep_us(long long) __attribute__((weak));
extern long long pad_real_us(void) __attribute__((weak));
static void host_wait(void)
{
    if (pad_real_sleep_us) pad_real_sleep_us(50);
    else usleep(50);
}

static void say(const char *s) { write(2, s, strlen(s)); }

/* ---------------- ring ---------------- */
static padgl_hdr *hdr;
static unsigned char *ring;
static unsigned int ring_bytes;
static int bridge_dead;

static int bridge_init(void)
{
    static int tried;
    const char *path;
    int fd;
    void *p;
    unsigned long total;

    if (hdr) return 1;
    if (tried) return 0;
    tried = 1;

    path = getenv("PAD_GL_BRIDGE");
    if (!path || !path[0]) return 0;

    fd = open(path, 2 /*O_RDWR*/);
    if (fd < 0) { say("[bridge] cannot open the shared ring; is padgl-host running?\n"); return 0; }

    /* Map the header alone first so the real size can be read from it. */
    p = mmap(0, PADGL_HDR_BYTES, 3 /*RW*/, 1 /*MAP_SHARED*/, fd, 0);
    if (!p || p == (void *)-1) { say("[bridge] mmap of the header failed\n"); close(fd); return 0; }
    {
        padgl_hdr *h = (padgl_hdr *)p;
        if (h->magic != PADGL_MAGIC || h->version != PADGL_VERSION) {
            say("[bridge] ring magic/version mismatch\n"); close(fd); return 0;
        }
        ring_bytes = h->ring_bytes;
    }
    total = (unsigned long)PADGL_HDR_BYTES + ring_bytes;
    p = mmap(0, total, 3, 1, fd, 0);
    close(fd);
    if (!p || p == (void *)-1) { say("[bridge] mmap of the ring failed\n"); return 0; }

    hdr  = (padgl_hdr *)p;
    ring = (unsigned char *)p + PADGL_HDR_BYTES;
    hdr->guest_alive = 1;
    {
        char t[120];
        snprintf(t, sizeof t, "[bridge] attached, ring %u MB, host target %ux%u\n",
                 ring_bytes >> 20, hdr->fb_w, hdr->fb_h);
        say(t);
    }
    return 1;
}

/* Head value reserve() captured for the command now being emitted.  emit()
 * publishes head as resv_base + need — an ABSOLUTE store, never `+=` on the
 * live header.  A leave-running save can freeze the guest INSIDE emit()
 * (between reserve and publish) while the not-yet-killed guest plays on and
 * advances the shared head; a `+=` after restore then publishes `need` bytes
 * at the LIVE head while the payload sits at the save-time offset, and the
 * host dispatches lap-old ring bytes as a command — the Mesa
 * memcpy-from-near-NULL padglhost crash.  The absolute store makes a
 * mid-emit restore step head BACKWARD to the guest's true position instead,
 * which is exactly the state padglhost's rewound-counters guard resyncs on
 * (one command dropped, renderer lives).  Single producer, one emitting
 * thread, so outside that restore window this is identical to `+=`. */
static unsigned long long resv_base;

/* Reserve n bytes, waiting for the host to drain if the ring is full. */
static unsigned char *reserve(unsigned int n, unsigned int *at)
{
    unsigned long long head, tail;
    int spins = 0;
    if (!hdr || bridge_dead) return 0;
    n = (n + 7u) & ~7u;
    if (n > ring_bytes / 2) { say("[bridge] command too large for the ring\n"); return 0; }
    for (;;) {
        head = hdr->head;
        tail = hdr->tail;
        if (head - tail + n <= ring_bytes) break;
        if (++spins > 200000) { bridge_dead = 1; say("[bridge] host stalled; giving up\n"); return 0; }
        host_wait();
    }
    resv_base = head;
    *at = (unsigned int)(resv_base % ring_bytes);
    return ring;
}

static void ring_put(unsigned int off, const void *src, unsigned int n)
{
    unsigned int first = ring_bytes - off;
    if (n <= first) memcpy(ring + off, src, n);
    else { memcpy(ring + off, src, first);
           memcpy(ring, (const unsigned char *)src + first, n - first); }
}

/* One command: header + up to two payload chunks (fixed args, then bulk data). */
static void emit(unsigned int op, const void *a, unsigned int alen,
                 const void *b, unsigned int blen)
{
    padgl_cmd c;
    unsigned int need, off;
    if (!bridge_init()) return;
    c.op = op;
    c.len = alen + blen;
    need = (unsigned int)sizeof c + ((c.len + 7u) & ~7u);
    /* PAD-2547: a rewind's snapshot is only taken with this 0 (padgl.h). */
    hdr->emit_busy = 1;
    if (!reserve(need, &off)) { hdr->emit_busy = 0; return; }
    ring_put(off, &c, sizeof c);
    off = (off + (unsigned int)sizeof c) % ring_bytes;
    if (alen) { ring_put(off, a, alen); off = (off + alen) % ring_bytes; }
    if (blen) { ring_put(off, b, blen); }
    hdr->head = resv_base + need;      /* absolute, not += — see resv_base */
    __sync_synchronize();
    hdr->emit_busy = 0;
}

static void emit_u(unsigned int op, const unsigned int *v, unsigned int count)
{ emit(op, v, count * 4u, 0, 0); }

/* ---------------- guest-side shadow state ---------------- */
/* Overridable at build time, and padglhost.c must agree (the uniform and
 * attribute tokens are program * slots): the Spike 3 build (s3build.sh) uses
 * 1024, because Godot 4 builds well past 128 programs and every uniform of a
 * program at or above the limit went unset - its video pass is program 144,
 * whose colour transform stayed 0 and drew the video black (PAD-1090). */
#ifndef MAXPROG
#define MAXPROG 128
#endif
#define MAXUNI  32

typedef struct { char name[40]; } Uni;
static struct { Uni u[MAXUNI]; int n; } prog_uni[MAXPROG];

static int blend_src = 1, blend_dst = 0;          /* shadowed: read back per frame */
static int fb_w = 1920, fb_h = 1080;
static int frame_no;
static void viv_probe_own(void);          /* item 67, defined with viv_tab */
static unsigned cur_unit;                /* tentative: defined with its comment below */
static unsigned cur_tex2d[16];
static unsigned cur_fbo_shadow;          /* item 67: the bound framebuffer */

/* PAD-1128: STATE QUERIES ARE ANSWERED FROM WHAT THE GAME SET.
 *
 * The queries are answered here, never by the host (a round trip per call),
 * and they used to be answered with constants: glIsEnabled said 1 for every
 * capability, glGetIntegerv said 0 for everything it did not know - and for
 * GL_VIEWPORT and GL_SCISSOR_BOX wrote only the first of their four ints,
 * leaving the caller's other three as whatever its stack held. Code that
 * saves state, draws, and puts the state back (a render pass into a texture:
 * Jaws' video mode draws its 3D background that way) restored a viewport of
 * stack garbage, re-bound framebuffer 0 instead of its own, and switched ON
 * every capability it had found "on" - so after Jaws' video mode the LCD
 * showed a few HUD pieces, enlarged and shifted, over no video at all, for
 * the rest of the game. The guest shadows below keep what was really set;
 * each query nothing tracks says so in the run log, once. */
static int vp_box[4], sc_box[4], vp_set, sc_set;
static unsigned cur_prog_shadow, cur_vao_shadow, read_fbo_shadow;
static unsigned elem_buf[1024];          /* GL_ELEMENT_ARRAY_BUFFER_BINDING per VAO */
static unsigned blend_eq_rgb = 0x8006, blend_eq_a = 0x8006;          /* FUNC_ADD */
static unsigned blend_s_rgb = 1, blend_d_rgb = 0, blend_s_a = 1, blend_d_a = 0;
#define NCAPS 16
static unsigned cap_id[NCAPS];
static unsigned char cap_on[NCAPS];
static int ncaps;
static unsigned char *cap_slot(unsigned cap, int make)
{
    int i;
    for (i = 0; i < ncaps; i++) if (cap_id[i] == cap) return &cap_on[i];
    if (!make || ncaps >= NCAPS) return 0;
    cap_id[ncaps] = cap;
    cap_on[ncaps] = (cap == 0x0BD0u);                    /* GL_DITHER starts on */
    return &cap_on[ncaps++];
}
static int cap_is_on(unsigned cap)
{
    unsigned char *c = cap_slot(cap, 0);
    return c ? *c : cap == 0x0BD0u;
}
static void say(const char *m);
static int envint(const char *n, int dflt);
/* PAD_GL_QLOG=1: every distinct (query, value asked for, caller) once - which
 * state a game reads back, and from where (a save/restore pair shows as the
 * same caller asking twice). */
static int qlog = -1;
static void query_note(const char *fn, unsigned p, unsigned long from)
{
    static unsigned long seen_p[128], seen_from[128];
    static int n;
    int i;
    char m[120];
    if (qlog < 0) qlog = envint("PAD_GL_QLOG", 0);
    if (!qlog) return;
    for (i = 0; i < n; i++) if (seen_p[i] == p && seen_from[i] == from) return;
    if (n >= 128) return;
    seen_p[n] = p; seen_from[n] = from; n++;
    snprintf(m, sizeof m, "[gl] query %s 0x%x from 0x%lx (frame %d, fbo %u)\n",
             fn, p, from, frame_no, cur_fbo_shadow);
    say(m);
}
static void query_untracked(const char *fn, unsigned p)
{
    static unsigned said[32];
    static int n;
    int i;
    char m[96];
    for (i = 0; i < n; i++) if (said[i] == p) return;
    if (n >= 32) return;
    said[n++] = p;
    snprintf(m, sizeof m, "[gl] %s 0x%x: not tracked, answered 0 (PAD-1128)\n", fn, p);
    say(m);
}
static void caller_note(const char *what, unsigned long ra, unsigned a,
                        unsigned b, unsigned c);

static int envint(const char *n, int dflt)
{
    char *p = getenv(n);
    int v = 0, any = 0;
    if (!p) return dflt;
    while (*p >= '0' && *p <= '9') { v = v * 10 + (*p - '0'); p++; any = 1; }
    return any ? v : dflt;
}

int pad_fb_width(void)  { fb_w = envint("PAD_GL_W", 1920); return fb_w; }
int pad_fb_height(void) { fb_h = envint("PAD_GL_H", 1080); return fb_h; }

/* eglshim reports these; keep the symbols so it links against either backend. */
long pad_readback_counts(long *e, long *i, long *u, long *a, long *s, long *p)
{ *e = *i = *u = *a = *s = *p = 0; return frame_no; }
long pad_getintegerv_hist(unsigned int *names, long *counts)
{ int k; for (k = 0; k < 8; k++) { names[k] = 0; counts[k] = 0; } return 8; }

/* item 44: eglshim announces which display the ops that follow belong to.
 * Through emit_u so it is ordered with the draws in the ring - a target that
 * bypassed the ring could overtake the scene it labels. */
void pad_target(int disp)
{
    unsigned int v[1];
    if (!bridge_init()) return;
    v[0] = (unsigned int)disp;
    emit_u(PADGL_TARGET, v, 1);
}

void pad_present(void)
{
    unsigned int v[2];
    if (!bridge_init()) return;
    frame_no++;
    viv_probe_own();                                     /* item 67 */
    v[0] = (unsigned int)frame_no;
    v[1] = pad_real_us ? (unsigned int)pad_real_us() : 0;    /* PAD-2709: when, for a video */
    emit_u(PADGL_SWAP, v, pad_real_us ? 2 : 1);
    hdr->frame_seq++;
    /* Frames in flight. Every one of these is 16.7 ms between the game reacting
     * to a switch and the picture showing it, so this is an input-latency knob
     * as much as a throughput one. 1 is the responsive setting and costs a
     * little guest/host overlap; PAD_GL_INFLIGHT raises it if a slower host ever
     * needs the slack back. */
    {
        static int inflight = -1;
        int spins = 0;
        if (inflight < 0) inflight = envint("PAD_GL_INFLIGHT", 1);
        while (hdr->frame_seq - hdr->frame_ack > (unsigned long long)inflight) {
            if (++spins > 200000) { bridge_dead = 1; break; }
            host_wait();
        }
    }
}

/* PAD-617: WHO STILL NEEDS A VIDEO RING SLOT. gstvid.c hands the game a frame
 * by pointing it at a padvid ring slot, and the renderer reads that slot only
 * when it reaches the upload command - a frame or two after the game named
 * it, and the game names it again every tick until it picks up the next
 * frame. A slot freed the moment the next frame is HANDED can be refilled by
 * the decoder before then, and the renderer shows a frame from the future
 * followed by the one it should have shown: video that stutters and runs
 * back (DragonRR, Godzilla).
 *
 * So the bridge remembers, per ring offset, the command-stream position of
 * the last upload that named it and the frame it was in, and gstvid.c asks
 * before it lets the host reuse a slot. Positions are the low 32 bits of
 * head/tail, compared by difference: one store on this 32-bit guest, so the
 * video thread can never read half of one. A libGLESv2 without these
 * (gstvid finds them with dlsym) leaves gstvid freeing at handoff, as before. */
#define VIDREF_MAX 64
static struct { long off; volatile unsigned pos; volatile int frame; }
    vidref[VIDREF_MAX];
static volatile int vidref_n;

static void vidref_note(long off)
{
    int i, n = vidref_n;
    for (i = 0; i < n; i++)
        if (vidref[i].off == off) break;
    if (i == n) {
        if (n == VIDREF_MAX) return;
        vidref[i].off = off;
    }
    vidref[i].frame = frame_no;
    vidref[i].pos = (unsigned)hdr->head;
    if (i == n) vidref_n = n + 1;      /* published last: entry is whole */
}

/* 1 and the slot's last upload (position, frame) if one ever named `off`. */
int pad_gl_vid_ref(long off, unsigned *pos, int *frame)
{
    int i, n = vidref_n;
    for (i = 0; i < n; i++)
        if (vidref[i].off == off) {
            *frame = vidref[i].frame;
            *pos = vidref[i].pos;
            return 1;
        }
    return 0;
}

/* How far the renderer has read, and the frame being built. 0 when there is
 * no renderer to wait for. */
int pad_gl_vid_progress(unsigned *tail, int *frame)
{
    if (!hdr || bridge_dead) return 0;
    *tail = (unsigned)*(volatile unsigned long long *)&hdr->tail;
    *frame = frame_no;
    return 1;
}

/* ---------------- GL entry points ---------------- */
#define U(...) do { unsigned int _v[] = { __VA_ARGS__ }; \
                    emit_u(op_, _v, sizeof _v / 4u); } while (0)

/* PAD_GL_VPLOG=1 - say what rectangle the GUEST asked to draw into.
 *
 * Item 42: a menu came up with the picture in a band exactly half the
 * framebuffer height, vertically centred, and no menu text - with ZERO GL
 * errors, zero Radium errors, and the guest rendering happily at 52.9 fps.
 * Nothing was failing, so the only question is who chose that rectangle: the
 * game, or us placing its output. Both viewport and scissor are forwarded to
 * the host and NEITHER SIDE PRINTED THEM, so those two answers were
 * indistinguishable from outside the process.
 *
 * DEDUPED, because these are per-frame calls and an undeduped log at 50 fps
 * buries the run in its own noise. Only a CHANGE prints - which is exactly the
 * interesting event, since a screen that switches to a half-height viewport
 * says so in one line and then stays quiet.
 */
static int vplog = -1;
static void vp_say(const char *what, int x, int y, int w, int h)
{
    static int lx[2], ly[2], lw[2], lh[2], seen[2];
    int i = what[0] == 'v' ? 0 : 1;
    char b[120];
    if (vplog < 0) vplog = envint("PAD_GL_VPLOG", 0);
    if (!vplog) return;
    if (seen[i] && lx[i] == x && ly[i] == y && lw[i] == w && lh[i] == h) return;
    lx[i] = x; ly[i] = y; lw[i] = w; lh[i] = h; seen[i] = 1;
    snprintf(b, sizeof b, "[gl] %s %d,%d %dx%d   (fb %dx%d, frame %d)\n",
             what, x, y, w, h, fb_w, fb_h, frame_no);
    say(b);
}

int glViewport(int x, int y, int w, int h)
{ const unsigned int op_ = PADGL_VIEWPORT; vp_say("viewport", x, y, w, h);
  vp_box[0] = x; vp_box[1] = y; vp_box[2] = w; vp_box[3] = h; vp_set = 1;
  U((unsigned)x,(unsigned)y,(unsigned)w,(unsigned)h); return 0; }

int glScissor(int x, int y, int w, int h)
{ const unsigned int op_ = PADGL_SCISSOR; vp_say("scissor ", x, y, w, h);
  sc_box[0] = x; sc_box[1] = y; sc_box[2] = w; sc_box[3] = h; sc_set = 1;
  U((unsigned)x,(unsigned)y,(unsigned)w,(unsigned)h); return 0; }

int glClearColor(float r, float g, float b, float a)
{ float v[4]; v[0]=r; v[1]=g; v[2]=b; v[3]=a; emit(PADGL_CLEARCOLOR, v, 16, 0, 0); return 0; }

int glClear(unsigned int mask)
{ const unsigned int op_ = PADGL_CLEAR;
  if (cur_fbo_shadow)                                  /* item 67 */
      caller_note("clear offscreen fbo",
                  (unsigned long)__builtin_return_address(0),
                  cur_fbo_shadow, cur_tex2d[cur_unit & 15u], mask);
  U(mask); return 0; }

int glEnable(unsigned int cap)
{ const unsigned int op_ = PADGL_ENABLE; unsigned char *c = cap_slot(cap, 1);
  if (c) *c = 1;
  U(cap); return 0; }
int glDisable(unsigned int cap)
{ const unsigned int op_ = PADGL_DISABLE; unsigned char *c = cap_slot(cap, 1);
  if (c) *c = 0;
  U(cap); return 0; }
int glIsEnabled(unsigned int cap)                                   /* PAD-1128 */
{ query_note("glIsEnabled", cap, (unsigned long)__builtin_return_address(0));
  return cap_is_on(cap); }

int glBlendFunc(unsigned int s, unsigned int d)
{ const unsigned int op_ = PADGL_BLENDFUNC; blend_src = (int)s; blend_dst = (int)d;
  blend_s_rgb = blend_s_a = s; blend_d_rgb = blend_d_a = d; U(s,d); return 0; }

int glBlendFuncSeparate(unsigned int s, unsigned int d, unsigned int as, unsigned int ad)
{ const unsigned int op_ = PADGL_BLENDFUNCSEP; blend_src = (int)s; blend_dst = (int)d;
  blend_s_rgb = s; blend_d_rgb = d; blend_s_a = as; blend_d_a = ad; U(s,d,as,ad); return 0; }

int glBlendEquation(unsigned int m)
{ const unsigned int op_ = PADGL_BLENDEQ; blend_eq_rgb = blend_eq_a = m; U(m); return 0; }
int glBlendEquationSeparate(unsigned int r, unsigned int a)
{ const unsigned int op_ = PADGL_BLENDEQSEP; blend_eq_rgb = r; blend_eq_a = a; U(r,a); return 0; }

/* ★ PAD-441: OBJECT NAMES GO ROUND, BUT NEVER ONTO ONE STILL IN USE.
 *
 * Every kind of name used to come off a bare counter that went back to 1 at
 * its limit (4096 textures, buffers and shader objects, 1024 VAOs, 256 FBOs)
 * and handed out whatever came next, live or not. The host keeps ONE object
 * per guest name, so a name handed out again while the game still drew with
 * its first owner re-pointed that owner at the newcomer: a long enough
 * session of a game that builds and drops scene textures as it plays (James
 * Bond LE 1.06, luvthatapex) came round, and the screen went to pieces -
 * pictures showing other pictures, a font page where a picture belonged.
 *
 * So each kind remembers which of its names are live. The counter still walks
 * round, which keeps a just-deleted name the LAST to come back (the host's
 * graveyards rely on that for save states); it steps over live names; and
 * only a kind with every name live hands one out again, loudly, because that
 * picture will be wrong. Shaders, programs and FBOs are never released: the
 * bridge's deletes for them are no-ops, and the host's save-state journal
 * rebuilds a program from its shaders' guest names, so those must never be
 * re-used. PAD_GL_NAME_CAP=n shrinks every kind to n names so a rig run comes
 * round in minutes instead of half an hour. */
struct name_pool {
    const char *what;
    int next, max, live_n;
    unsigned rounds, full;
    unsigned char *live;
};
static unsigned char live_tex[4096], live_buf[4096], live_obj[4096];
static unsigned char live_vao[1024], live_fbo[256];
static struct name_pool pool_tex = { "texture", 1, 4096, 0, 0, 0, live_tex };
static struct name_pool pool_buf = { "buffer", 1, 4096, 0, 0, 0, live_buf };
static struct name_pool pool_obj = { "shader/program", 1, 4096, 0, 0, 0, live_obj };
static struct name_pool pool_vao = { "vertex array", 1, 1024, 0, 0, 0, live_vao };
static struct name_pool pool_fbo = { "framebuffer", 1, 256, 0, 0, 0, live_fbo };

static int name_limit(const struct name_pool *p)
{
    static int cap = -1;
    if (cap < 0) cap = envint("PAD_GL_NAME_CAP", 0);
    return cap > 1 && cap < p->max ? cap : p->max;
}

static void name_step(struct name_pool *p, int lim)
{
    char m[160];
    if (++p->next < lim) return;
    p->next = 1;
    if (++p->rounds > 8) return;
    snprintf(m, sizeof m, "[bridge] %s names came round (round %u, %d of %d "
             "live, frame %d); live ones are stepped over\n",
             p->what, p->rounds, p->live_n, lim - 1, frame_no);
    say(m);
}

static unsigned name_take(struct name_pool *p)
{
    int lim = name_limit(p), i, v;
    if (p->next >= lim) p->next = 1;
    for (i = 1; i < lim; i++) {
        v = p->next;
        name_step(p, lim);
        if (!p->live[v]) { p->live[v] = 1; p->live_n++; return (unsigned)v; }
    }
    v = p->next;
    name_step(p, lim);
    if (p->full++ < 4) {
        char m[160];
        snprintf(m, sizeof m, "[bridge] every %s name is in use (%d) - handing "
                 "out %d AGAIN; whatever still uses it will draw wrong\n",
                 p->what, lim - 1, v);
        say(m);
    }
    return (unsigned)v;
}

static void name_drop(struct name_pool *p, unsigned v)
{
    if (v && v < (unsigned)p->max && p->live[v]) { p->live[v] = 0; p->live_n--; }
}

/* ---- textures ---- */
int glGenTextures(int n, unsigned int *ids)
{
    int i;
    for (i = 0; i < n; i++) {
        const unsigned int op_ = PADGL_GENTEX;
        ids[i] = name_take(&pool_tex);
        U(ids[i]);
    }
    return 0;
}
int glDeleteTextures(int n, const unsigned int *ids)
{ int i; for (i = 0; i < n; i++) { const unsigned int op_ = PADGL_DELTEX;
    name_drop(&pool_tex, ids[i]); U(ids[i]); } return 0; }

/* ★ ITEM 43: WHICH TEXTURE THE VIVANTE DIRECT-TEXTURE CALLS MEAN.
 *
 * glTexDirectVIVMap / glTexDirectVIV / glTexDirectInvalidateVIV take a TARGET
 * and no texture name - the extension names the texture implicitly, by what is
 * bound. So the only way to answer "which texture is this registration for" is
 * to shadow the binding here, and until 2026-08-12 this file did not: it kept
 * ONE process-global registration, and the service menu paid for it for a week.
 * The menu binds its own 1024x256 RGBA DMD texture and invalidates it; the
 * global was last written by the video path; so the bridge sent the VIDEO's
 * 1360x768 I420 registration and the host uploaded video pixels into the menu's
 * quad. That is the band, and the game was drawing its menu correctly the whole
 * time. Captured proof, C:\tmp\item43_pathA_phase1.txt: `BINDTEX 3553 2`
 * immediately followed by `TEXDIRECT 1360 768 36805` - texture 2 asked for,
 * video's registration sent.
 *
 * Keying on the bound GL_TEXTURE_2D name is sound for every user in this
 * binary, checked in the disassembly rather than assumed: Texture::Texture
 * (0x4d9dd4) binds at 0x4d9e10 BEFORE both direct calls and unbinds only at
 * 0x4d9fac; Texture::SetPixels binds through the virtual Bind() at 0x4da10c
 * before invalidating at 0x4da12c; and the video path binds [this+332] before
 * its Map. Every one of them has its texture bound at both moments. */
static unsigned cur_unit;                /* index, not the GL_TEXTURE0 enum */
static unsigned cur_tex2d[16];

/* ★ ITEM 67 (mando_le's holographic topper, display 2). The host census
 * showed display 2 drawing ONE thing for a whole run - a program sampling
 * texture 2, the 1360x768 buffer glTexDirectVIV handed out at boot - and
 * texture 2's fill counters at zero on every upload path, while the guest
 * decoded the topper's 1280x800 clips and handed 30 frames/s to the game.
 * The only bridge complaint in the run was one "Invalidate on a texture
 * that never registered" at boot, after which that moan was silenced for
 * good. Three things follow, all here:
 *   - the 2D shadow above only follows GL_TEXTURE_2D binds; remember the
 *     LAST bind on ANY target too, say which non-2D targets are bound, and
 *     let an Invalidate that misses the 2D shadow fall back to a
 *     registration under the last-bound name;
 *   - say what every early miss was bound to, and keep counting;
 *   - probe the allocated buffers themselves once every 30 frames: if the
 *     game writes topper frames into one with the CPU and never says so
 *     (the Vivante driver samples the memory live, so on the machine it
 *     needs no Invalidate), the bytes change, and this is the only place
 *     that can see it. */
static unsigned last_bind_t, last_bind_id, last_bind_unit;

/* item 67, round five: the game composes the topper scene EMPTY - the op dump
 * shows "clear FBO 1, present texture 2" and no draw into FBO 1 ever, with
 * the display size right. So the question is WHICH GAME CODE renders that
 * layer and why it draws nothing, and the cheapest answer is the game's own
 * return addresses: who clears an off-screen FBO, who attaches which texture
 * to it, who Maps/Invalidates a direct texture, who draws. Said once per
 * (what, call site), capped, as guest virtual addresses ready for the
 * disassembly. */
static void caller_note(const char *what, unsigned long ra, unsigned a,
                        unsigned b, unsigned c)
{
    static unsigned long seen[48];
    static const char *seen_what[48];
    static int n;
    int i;
    for (i = 0; i < n; i++)
        if (seen[i] == ra && seen_what[i] == what) return;
    if (n < 48) { seen[n] = ra; seen_what[n] = what; n++; }
    {
        char m[128];
        snprintf(m, sizeof m, "[bridge] item67: %s from 0x%lx (fbo %u tex %u "
                 "arg %u)\n", what, ra, a, b, c);
        say(m);
    }
}

/* item 51: two guest texture names can wrap ONE buffer (star_wars allocates
 * its playfield-LCD framebuffer through glTexDirectVIV on one name and Maps
 * the returned pointer under another - render target and sampler of the
 * same memory, the Vivante zero-copy idiom). The host has no shared backing,
 * so the EMITTED name is translated to the canonical one; the guest-side
 * shadows keep the game's own names. */
static unsigned viv_alias(unsigned name);

int glBindTexture(unsigned int t, unsigned int id)
{ const unsigned int op_ = PADGL_BINDTEX;
  if (t == 0x0DE1u) cur_tex2d[cur_unit & 15u] = id;   /* GL_TEXTURE_2D */
  else {                                               /* item 67 */
      static int said;
      if (said < 8) {
          char m[96];
          said++;
          snprintf(m, sizeof m, "[bridge] item67: bind target 0x%x tex %u "
                   "on unit %u\n", t, id, cur_unit);
          say(m);
      }
  }
  last_bind_t = t; last_bind_id = id; last_bind_unit = cur_unit;
  U(t,viv_alias(id)); return 0; }
int glActiveTexture(unsigned int u)
{ const unsigned int op_ = PADGL_ACTIVETEX; cur_unit = (u - 0x84C0u) & 15u; U(u); return 0; }
int glTexParameteri(unsigned int t, unsigned int p, int v)
{ const unsigned int op_ = PADGL_TEXPARAM; U(t,p,(unsigned)v); return 0; }

static unsigned int pixel_bytes(unsigned int fmt, unsigned int type, int w, int h)
{
    unsigned int c = 4;
    switch (fmt) {
    case 0x1908: c = 4; break;                       /* RGBA            */
    case 0x1907: c = 3; break;                       /* RGB             */
    case 0x190A: c = 2; break;                       /* LUMINANCE_ALPHA */
    case 0x1909: case 0x1906: case 0x1903: c = 1; break;
    default: c = 4; break;
    }
    if (type != 0x1401) c = 2;                       /* packed 16-bit types */
    return c * (unsigned)w * (unsigned)h;
}

/* PAD-1427: GL_UNPACK_ALIGNMENT.  The game never sets it (its textures are RGBA, every row a multiple of 4
 * bytes), but the card's own boot_display - the message screen a Send to machine shows - uploads its font's
 * one-byte glyphs at alignment 1.  The host replays every upload at GL's default alignment 4, so a row the
 * guest packed tighter is repacked here to 4-byte rows before it goes; an aligned upload goes as it always did. */
#ifndef PAD_GLBRIDGE_HOST_PIXELSTORE
static int unpack_align = 4;
static unsigned char repack_buf[256 * 1024];

void glPixelStorei(unsigned int pname, int param)
{
    if (pname == 0x0CF5 && (param == 1 || param == 2 || param == 4 || param == 8))
        unpack_align = param;
}

/* *px* as the host reads it (rows of a multiple of 4 bytes); *bytes* is set to its length */
static const void *host_rows(unsigned int fmt, unsigned int type, int w, int h, const void *px,
                             unsigned int *bytes)
{
    unsigned int row = pixel_bytes(fmt, type, w, 1), src, dst, y;
    src = (row + (unsigned)unpack_align - 1) & ~((unsigned)unpack_align - 1);
    dst = (row + 3u) & ~3u;
    *bytes = dst * (unsigned)h;
    if (!px || src == dst)
        return px;
    if (*bytes > sizeof repack_buf) {         /* too big to repack: sent as before */
        *bytes = pixel_bytes(fmt, type, w, h);
        return px;
    }
    for (y = 0; y < (unsigned)h; y++)
        memcpy(repack_buf + y * dst, (const unsigned char *)px + y * src, row);
    return repack_buf;
}
#else
/* PAD-1506: the Spike 3 rig (s3gl.c, which #includes this file) has a glPixelStorei of its own that hands the
 * alignment to its host renderer (PADGL_PIXELSTORE), so here an upload goes exactly as it did before PAD-1427 */
static const void *host_rows(unsigned int fmt, unsigned int type, int w, int h, const void *px,
                             unsigned int *bytes)
{
    *bytes = pixel_bytes(fmt, type, w, h);
    return px;
}
#endif

int glTexImage2D(unsigned int target, int level, int ifmt, int w, int h,
                 int border, unsigned int fmt, unsigned int type, const void *px)
{
    unsigned int a[7], n = 0;
    const void *data = px ? host_rows(fmt, type, w, h, px, &n) : 0;
    (void)target; (void)border;
    a[0] = (unsigned)level; a[1] = (unsigned)ifmt; a[2] = (unsigned)w; a[3] = (unsigned)h;
    a[4] = fmt; a[5] = type; a[6] = px ? n : 0;
    emit(PADGL_TEXIMAGE, a, sizeof a, data, a[6]);
    return 0;
}

int glTexSubImage2D(unsigned int target, int level, int x, int y, int w, int h,
                    unsigned int fmt, unsigned int type, const void *px)
{
    unsigned int a[8], n = 0;
    const void *data = px ? host_rows(fmt, type, w, h, px, &n) : 0;
    (void)target;
    a[0] = (unsigned)level; a[1] = (unsigned)x; a[2] = (unsigned)y;
    a[3] = (unsigned)w; a[4] = (unsigned)h; a[5] = fmt; a[6] = type;
    a[7] = px ? n : 0;
    emit(PADGL_TEXSUBIMAGE, a, sizeof a, data, a[7]);
    return 0;
}

int glCompressedTexImage2D(unsigned int target, int level, unsigned int ifmt,
                           int w, int h, int border, int size, const void *data)
{
    unsigned int a[5];
    (void)target; (void)border;
    a[0] = (unsigned)level; a[1] = ifmt; a[2] = (unsigned)w; a[3] = (unsigned)h;
    a[4] = (unsigned)(size > 0 ? size : 0);
    emit(PADGL_TEXCOMPRESSED, a, sizeof a, data, a[4]);
    return 0;
}

/* ★ NOT A STUB ANY MORE (2026-09-01, king_kong_le). This returned 0 and sent
 * nothing, which is invisible right up until a title animates by patching a
 * compressed atlas in place: King Kong's intro curtain (ImageSeq_Curtains
 * Opening, two 512x512 BC3 atlases) stayed closed for the whole 30 s intro
 * while the film played behind it, and it looked exactly like a frozen video
 * - the audio ran, the clip channel handed 30 frames/s, and the picture never
 * changed. Wired through like glTexSubImage2D above; the host applies it with
 * glCompressedTexSubImage2D and journals it as an overlay on the level. */
int glCompressedTexSubImage2D(unsigned int t, int l, int x, int y, int w, int h,
                              unsigned int f, int size, const void *d)
{
    unsigned int a[7];
    (void)t;
    a[0] = (unsigned)l; a[1] = (unsigned)x; a[2] = (unsigned)y;
    a[3] = (unsigned)w; a[4] = (unsigned)h; a[5] = f;
    a[6] = (unsigned)(d && size > 0 ? size : 0);
    emit(PADGL_TEXCOMPRESSEDSUB, a, sizeof a, d, a[6]);
    return 0;
}

/* ---- buffers / vertex arrays ---- */
int glGenBuffers(int n, unsigned int *ids)
{ int i; for (i = 0; i < n; i++) { const unsigned int op_ = PADGL_GENBUF;
    ids[i] = name_take(&pool_buf); U(ids[i]); } return 0; }
int glDeleteBuffers(int n, const unsigned int *ids)
{ int i; for (i = 0; i < n; i++) { const unsigned int op_ = PADGL_DELBUF;
    name_drop(&pool_buf, ids[i]); U(ids[i]); } return 0; }
/* Which buffer is bound to GL_ARRAY_BUFFER, guest-side. Only glVertexAttribPointer
 * needs it, and only to tell an OFFSET from a POINTER - see below. */
static unsigned array_buffer_bound;

int glBindBuffer(unsigned int t, unsigned int id)
{ const unsigned int op_ = PADGL_BINDBUF;
  if (t == 0x8892 /* GL_ARRAY_BUFFER */) array_buffer_bound = id;
  else if (t == 0x8893 /* GL_ELEMENT_ARRAY_BUFFER: VAO state */) elem_buf[cur_vao_shadow & 1023u] = id;
  U(t,id); return 0; }

int glBufferData(unsigned int target, long size, const void *data, unsigned int usage)
{
    unsigned int a[3];
    a[0] = target; a[1] = usage; a[2] = (unsigned)(size > 0 ? size : 0);
    emit(PADGL_BUFDATA, a, sizeof a, data, data ? a[2] : 0);
    return 0;
}

int glBufferSubData(unsigned int target, long off, long size, const void *data)
{
    unsigned int a[3];
    a[0] = target; a[1] = (unsigned)off; a[2] = (unsigned)(size > 0 ? size : 0);
    emit(PADGL_BUFSUBDATA, a, sizeof a, data, data ? a[2] : 0);
    return 0;
}

int glGenVertexArrays(int n, unsigned int *ids)
{ int i; for (i = 0; i < n; i++) { const unsigned int op_ = PADGL_GENVAO;
    ids[i] = name_take(&pool_vao); U(ids[i]); } return 0; }
/* Nothing to send: the host re-makes the VAO when the name is genned again. */
int glDeleteVertexArrays(int n, const unsigned int *ids)
{ int i; for (i = 0; i < n; i++) name_drop(&pool_vao, ids[i]); return 0; }
int glBindVertexArray(unsigned int id)
{ const unsigned int op_ = PADGL_BINDVAO; cur_vao_shadow = id; U(id); return 0; }

/* CLIENT-SIDE VERTEX ARRAYS ARE NOT SUPPORTED, AND USED TO BE SILENT ABOUT IT.
 *
 * `ptr` means two different things in GLES2. With a buffer bound to
 * GL_ARRAY_BUFFER it is a byte OFFSET into that buffer, which is what the host
 * replays it as. With NO buffer bound it is a real POINTER into guest memory -
 * memory the host cannot read and would not know the length of - and replaying
 * it as an offset feeds the draw whatever happens to sit at that offset in
 * whichever buffer is bound. Arbitrary vertex attributes, arbitrary UVs.
 *
 * The whole game renders correctly, so it plainly uses buffers for everything
 * seen so far. This says so out loud the first time that stops being true,
 * because "a quad whose texture coordinates collapsed in one axis" is exactly
 * what item 6's TV inset looks like (adjacent columns differ by 0.53/255) and
 * a silent unsupported path is the worst place to go looking for it. */
int glVertexAttribPointer(unsigned int idx, int size, unsigned int type,
                          unsigned char norm, int stride, const void *ptr)
{
    const unsigned int op_ = PADGL_VERTEXATTRIB;
    if (!array_buffer_bound && ptr) {
        static int moaned;
        if (!moaned) {
            moaned = 1;
            say("[bridge] glVertexAttribPointer with NO array buffer bound - "
                "that is a CLIENT-SIDE array and this bridge cannot send it; "
                "the draw will read whatever is at that offset instead\n");
        }
    }
    U(idx, (unsigned)size, type, (unsigned)norm, (unsigned)stride, (unsigned long)ptr);
    return 0;
}
int glEnableVertexAttribArray(unsigned int i)
{ const unsigned int op_ = PADGL_ENABLEATTRIB; U(i); return 0; }
int glDisableVertexAttribArray(unsigned int i)
{ const unsigned int op_ = PADGL_DISABLEATTRIB; U(i); return 0; }

/* ---- shaders / programs ---- */
int glCreateShader(unsigned int type)
{
    const unsigned int op_ = PADGL_CREATESHADER;
    unsigned int id = name_take(&pool_obj);
    U(id, type);
    return (int)id;
}
int glCreateProgram(void)
{
    const unsigned int op_ = PADGL_CREATEPROGRAM;
    unsigned int id = name_take(&pool_obj);
    U(id);
    if (id < MAXPROG) prog_uni[id].n = 0;
    return (int)id;
}

int glShaderSource(unsigned int sh, int count, const char *const *str, const int *len)
{
    unsigned int a[2];
    int i;
    (void)len;
    if (!str) return 0;
    /* The game passes one string per shader in practice; concatenating would
     * need a scratch buffer, so send each chunk and let the host join them. */
    for (i = 0; i < count; i++) {
        unsigned int n = str[i] ? (unsigned int)strlen(str[i]) : 0;
        a[0] = sh; a[1] = n;
        emit(PADGL_SHADERSOURCE, a, sizeof a, str[i], n);
    }
    return 0;
}

int glCompileShader(unsigned int sh) { const unsigned int op_ = PADGL_COMPILESHADER; U(sh); return 0; }
int glAttachShader(unsigned int p, unsigned int s) { const unsigned int op_ = PADGL_ATTACHSHADER; U(p,s); return 0; }
int glDetachShader(unsigned int p, unsigned int s) { (void)p; (void)s; return 0; }
int glLinkProgram(unsigned int p) { const unsigned int op_ = PADGL_LINKPROGRAM; U(p); return 0; }
int glUseProgram(unsigned int p)  { const unsigned int op_ = PADGL_USEPROGRAM; cur_prog_shadow = p; U(p); return 0; }
int glDeleteShader(unsigned int s) { (void)s; return 0; }
int glDeleteProgram(unsigned int p) { (void)p; return 0; }

int glBindAttribLocation(unsigned int p, unsigned int idx, const char *name)
{
    unsigned int a[2];
    a[0] = p; a[1] = idx;
    emit(PADGL_BINDATTRIBLOC, a, sizeof a, name, name ? (unsigned int)strlen(name) : 0);
    return 0;
}

/* Attribute locations cannot be guessed: the host's linker assigns them, and
 * guessing gave every ImGui attribute index 0, so Position, UV and Color all
 * overwrote each other. Hand back a TOKEN encoding (program, slot) and let the
 * host resolve it by name - the same trick used for uniforms, and still no
 * round trip. */
static struct { char name[40]; } prog_attr[MAXPROG][PADGL_ATTR_PER_PROG];
static int prog_attr_n[MAXPROG];

int glGetAttribLocation(unsigned int p, const char *name)
{
    int i;
    unsigned int a[2];
    if (p >= MAXPROG || !name) return -1;
    for (i = 0; i < prog_attr_n[p]; i++)
        if (!strcmp(prog_attr[p][i].name, name))
            return (int)(PADGL_ATTR_TOKEN_BASE + p * PADGL_ATTR_PER_PROG + i);
    if (prog_attr_n[p] >= PADGL_ATTR_PER_PROG) return -1;
    i = prog_attr_n[p]++;
    snprintf(prog_attr[p][i].name, 40, "%s", name);
    a[0] = p; a[1] = (unsigned)i;
    emit(PADGL_REGATTRIB, a, sizeof a, name, (unsigned int)strlen(name));
    return (int)(PADGL_ATTR_TOKEN_BASE + p * PADGL_ATTR_PER_PROG + i);
}

/* Uniform "locations" handed to the game are (program, slot) pairs allocated
 * here; the host resolves slot -> real location from the registered name. */
int glGetUniformLocation(unsigned int p, const char *name)
{
    int i;
    unsigned int a[2];
    if (p >= MAXPROG || !name) return -1;
    for (i = 0; i < prog_uni[p].n; i++)
        if (!strcmp(prog_uni[p].u[i].name, name)) return (int)(p * MAXUNI + i);
    if (prog_uni[p].n >= MAXUNI) return -1;
    i = prog_uni[p].n++;
    snprintf(prog_uni[p].u[i].name, 40, "%s", name);
    a[0] = p; a[1] = (unsigned)i;
    emit(PADGL_REGUNIFORM, a, sizeof a, name, (unsigned int)strlen(name));
    return (int)(p * MAXUNI + i);
}

static void uniform(int loc, unsigned int kind, const void *data, unsigned int bytes)
{
    unsigned int a[3];
    if (loc < 0) return;
    a[0] = (unsigned)(loc / MAXUNI); a[1] = (unsigned)(loc % MAXUNI); a[2] = kind;
    emit(PADGL_UNIFORM, a, sizeof a, data, bytes);
}

int glUniform1f(int l, float a) { uniform(l, PADGL_U1F, &a, 4); return 0; }
int glUniform1i(int l, int a)   { uniform(l, PADGL_U1I, &a, 4); return 0; }
int glUniform2f(int l, float a, float b)
{ float v[2]; v[0]=a; v[1]=b; uniform(l, PADGL_U2F, v, 8); return 0; }
int glUniform3f(int l, float a, float b, float c)
{ float v[3]; v[0]=a; v[1]=b; v[2]=c; uniform(l, PADGL_U3F, v, 12); return 0; }
int glUniform4f(int l, float a, float b, float c, float d)
{ float v[4]; v[0]=a; v[1]=b; v[2]=c; v[3]=d; uniform(l, PADGL_U4F, v, 16); return 0; }
int glUniform4fv(int l, int n, const float *v) { (void)n; uniform(l, PADGL_U4FV, v, 16); return 0; }
int glUniformMatrix4fv(int l, int n, unsigned char tr, const float *v)
{ (void)n; (void)tr; uniform(l, PADGL_UM4FV, v, 64); return 0; }

/* ---- framebuffer objects ---- */
int glGenFramebuffers(int n, unsigned int *ids)
{ int i; for (i = 0; i < n; i++) { const unsigned int op_ = PADGL_GENFBO;
    ids[i] = name_take(&pool_fbo); U(ids[i]); } return 0; }
int glBindFramebuffer(unsigned int t, unsigned int id)
{ const unsigned int op_ = PADGL_BINDFBO;
  /* GL_FRAMEBUFFER binds both; GL_READ_FRAMEBUFFER (0x8CA8) only the read one */
  if (t != 0x8CA8u) cur_fbo_shadow = id;
  if (t != 0x8CA9u) read_fbo_shadow = id;
  U(t,id); return 0; }
int glFramebufferTexture2D(unsigned int t, unsigned int att, unsigned int tt,
                           unsigned int tex, int level)
{ const unsigned int op_ = PADGL_FBOTEX;
  caller_note("attach texture to fbo",                 /* item 67 */
              (unsigned long)__builtin_return_address(0),
              cur_fbo_shadow, tex, att);
  U(t,att,tt,viv_alias(tex),(unsigned)level); return 0; }   /* item 51 */
int glCheckFramebufferStatus(unsigned int t) { (void)t; return 0x8CD5; }

/* ---- draws ---- */
int glDrawArrays(unsigned int mode, int first, int count)
{ const unsigned int op_ = PADGL_DRAWARRAYS;
  caller_note("draw",                                  /* item 67 */
              (unsigned long)__builtin_return_address(0),
              cur_fbo_shadow, cur_tex2d[cur_unit & 15u], (unsigned)count);
  U(mode,(unsigned)first,(unsigned)count); return 0; }

int glDrawElements(unsigned int mode, int count, unsigned int type, const void *idx)
{ const unsigned int op_ = PADGL_DRAWELEMENTS;
  caller_note("draw",                                  /* item 67 */
              (unsigned long)__builtin_return_address(0),
              cur_fbo_shadow, cur_tex2d[cur_unit & 15u], (unsigned)count);
  U(mode,(unsigned)count,type,(unsigned long)idx); return 0; }

int glDrawRangeElements(unsigned int mode, unsigned int s, unsigned int e,
                        int count, unsigned int type, const void *idx)
{ (void)s; (void)e; return glDrawElements(mode, count, type, idx); }

int glDrawBuffers(int n, const unsigned int *b) { (void)n; (void)b; return 0; }

/* ---- queries, answered locally: see the header comment ---- */
int glGetError(void) { return 0; }

int glGetIntegerv(unsigned int p, int *v)
{
    query_note("glGetIntegerv", p, (unsigned long)__builtin_return_address(0));
    if (!v) return 0;
    switch (p) {
    case 0x80CB: *v = (int)blend_s_a; break;     /* GL_BLEND_SRC_ALPHA - per frame */
    case 0x80CA: *v = (int)blend_d_a; break;     /* GL_BLEND_DST_ALPHA - per frame */
    case 0x0D33: *v = 4096; break;
    case 0x8872: *v = 8;    break;
    case 0x8DFB: case 0x8DFC: *v = 256; break;
    case 0x8869: *v = 16;   break;
    /* PAD-1128: what the game set (see "STATE QUERIES" above) */
    case 0x0BA2:                                  /* GL_VIEWPORT    */
        v[0] = vp_set ? vp_box[0] : 0; v[1] = vp_set ? vp_box[1] : 0;
        v[2] = vp_set ? vp_box[2] : fb_w; v[3] = vp_set ? vp_box[3] : fb_h; break;
    case 0x0C10:                                  /* GL_SCISSOR_BOX */
        v[0] = sc_set ? sc_box[0] : 0; v[1] = sc_set ? sc_box[1] : 0;
        v[2] = sc_set ? sc_box[2] : fb_w; v[3] = sc_set ? sc_box[3] : fb_h; break;
    case 0x8CA6: *v = (int)cur_fbo_shadow; break;  /* (DRAW_)FRAMEBUFFER_BINDING */
    case 0x8CAA: *v = (int)read_fbo_shadow; break; /* READ_FRAMEBUFFER_BINDING   */
    case 0x8B8D: *v = (int)cur_prog_shadow; break; /* CURRENT_PROGRAM            */
    case 0x85B5: *v = (int)cur_vao_shadow; break;  /* VERTEX_ARRAY_BINDING       */
    case 0x8894: *v = (int)array_buffer_bound; break;
    case 0x8895: *v = (int)elem_buf[cur_vao_shadow & 1023u]; break;
    case 0x84E0: *v = (int)(0x84C0u + cur_unit); break;      /* ACTIVE_TEXTURE */
    case 0x8069: *v = (int)cur_tex2d[cur_unit & 15u]; break;  /* TEXTURE_BINDING_2D */
    case 0x8009: *v = (int)blend_eq_rgb; break;    /* BLEND_EQUATION(_RGB)       */
    case 0x883D: *v = (int)blend_eq_a; break;      /* BLEND_EQUATION_ALPHA       */
    case 0x80C9: *v = (int)blend_s_rgb; break;     /* BLEND_SRC_RGB              */
    case 0x80C8: *v = (int)blend_d_rgb; break;     /* BLEND_DST_RGB              */
    case 0x0BE2: case 0x0B71: case 0x0C11: case 0x0B44: case 0x0B90:
    case 0x0BD0: case 0x8037: case 0x809E: case 0x80A0: case 0x8C89:
        *v = cap_is_on(p); break;                  /* a capability, as 0 / 1     */
    default: *v = 0; query_untracked("glGetIntegerv", p); break;
    }
    return 0;
}
int glGetBooleanv(unsigned int p, unsigned char *v)
{
    int i[4] = { 0, 0, 0, 0 };
    if (!v) return 0;
    switch (p) {
    case 0x0C23: v[0] = v[1] = v[2] = v[3] = 1; return 0;   /* COLOR_WRITEMASK */
    case 0x0B72: v[0] = 1; return 0;                         /* DEPTH_WRITEMASK */
    case 0x0BE2: case 0x0B71: case 0x0C11: case 0x0B44: case 0x0B90:
    case 0x0BD0: case 0x8037: case 0x809E: case 0x80A0: case 0x8C89:
        v[0] = (unsigned char)cap_is_on(p); return 0;
    default:
        glGetIntegerv(p, i);
        v[0] = i[0] != 0;
        return 0;
    }
}
int glGetShaderiv(unsigned int s, unsigned int p, int *v) { (void)s;(void)p; if (v) *v = 1; return 0; }
int glGetProgramiv(unsigned int s, unsigned int p, int *v) { (void)s;(void)p; if (v) *v = 1; return 0; }
int glGetShaderInfoLog(unsigned int s, int m, int *l, char *b)
{ (void)s;(void)m; if (l) *l = 0; if (b) b[0] = 0; return 0; }
int glGetProgramInfoLog(unsigned int s, int m, int *l, char *b)
{ (void)s;(void)m; if (l) *l = 0; if (b) b[0] = 0; return 0; }
int glReadPixels(int x,int y,int w,int h,unsigned int f,unsigned int t,void *p)
{ (void)x;(void)y;(void)w;(void)h;(void)f;(void)t;(void)p; return 0; }

static const char *VENDOR   = "pinball-asset-decryptor";
static const char *RENDERER = "padgl bridge";
static const char *VERSION  = "OpenGL ES 3.0 padgl";
static const char *SLVER    = "OpenGL ES GLSL ES 3.00";
const char *glGetString(unsigned int n)
{
    switch (n) {
    case 0x1F00: return VENDOR;
    case 0x1F01: return RENDERER;
    case 0x1F02: return VERSION;
    case 0x8B8C: return SLVER;
    default: return "";
    }
}

/* ---------------- GL_VIV_direct_texture: THE VIDEO UPLOAD PATH ----------------
 *
 * The game never uploads a video frame with glTexImage2D. SpiVideoStreamDecoder
 * (0x5c0368) binds its own texture and calls
 *
 *     glTexDirectVIVMap(GL_TEXTURE_2D, w, h, GL_VIV_I420, &planes, &~0)
 *     glTexDirectInvalidateVIV(GL_TEXTURE_2D)
 *
 * which are Vivante extensions resolved through eglGetProcAddress. On the real
 * machine the texture unit converts YUV to RGB itself. There is nothing like it
 * on the host, so the conversion happens there and the result is a plain RGBA
 * glTexImage2D. That is why watching TEXIMAGE for a sign of video was always
 * going to read zero: this path never touches it.
 *
 * Map only records; Invalidate is what sends. That is the extension's own
 * contract - Map hands over an address, Invalidate says its contents changed -
 * and it matters here because the game calls Map every frame with a new ring
 * slot, so sending on Map would upload a frame the game has not finished with.
 *
 * ★ ITEM 43: ONE REGISTRATION PER TEXTURE, NOT ONE PER PROCESS. This used to
 * be a single global struct, which is wrong for an extension that names its
 * texture by what is bound - see the comment above glBindTexture for how that
 * one global painted video into the service menu's DMD quad for a week. Eight
 * slots is generous: this binary has four direct-texture users in total (the
 * video, the DMD scene, the presenter, and Texture::Texture's allocate path).
 */
#define VIVMAX 8
struct viv_reg {
    unsigned used, name, w, h, fmt;
    unsigned alias_of;            /* item 51: this name Maps another texture's
                                   * OWN buffer - one memory, two names       */
    const unsigned char *px;      /* what Invalidate must send                */
    unsigned char *own;           /* this texture's OWN buffer, allocate path */
    unsigned long ownsz;
};
static struct viv_reg viv_tab[VIVMAX];

/* item 51: the emitted-name translation. star_wars builds its playfield-LCD
 * scene the Vivante zero-copy way: glTexDirectVIV allocates a buffer under
 * one texture name (the FBO render target), then glTexDirectVIVMap adopts
 * THE SAME pointer under a second name (the composite's sampler). On real
 * hardware both wrap one physical buffer; on the host they were two
 * unrelated textures, so the composite sampled memory nothing ever wrote
 * and the LCD scene composed black - through every present path, since
 * forever (item 27's "32.8% black frames" flicker was bright-vs-BLACK).
 * Detection is exact: a Map whose address equals another registration's own
 * buffer. Ring-slot video addresses can never trip this - they are compared
 * against `own` allocations only. */
static unsigned viv_alias(unsigned name)
{
    int i;
    if (!name) return name;
    for (i = 0; i < VIVMAX; i++)
        if (viv_tab[i].used && viv_tab[i].name == name
            && viv_tab[i].alias_of)
            return viv_tab[i].alias_of;
    return name;
}

/* The slot for the currently bound GL_TEXTURE_2D, claiming a free one if this
 * texture has not registered before. Null only if all eight are taken, which
 * this binary cannot do. */
static struct viv_reg *viv_slot(void)
{
    unsigned name = cur_tex2d[cur_unit & 15u];
    int i, free_i = -1;
    for (i = 0; i < VIVMAX; i++) {
        if (viv_tab[i].used) {
            if (viv_tab[i].name == name) return &viv_tab[i];
        } else if (free_i < 0) {
            free_i = i;
        }
    }
    if (free_i < 0) return 0;
    viv_tab[free_i].used = 1;
    viv_tab[free_i].name = name;
    return &viv_tab[free_i];
}

/* Lookup only - Invalidate must never invent a registration. */
static struct viv_reg *viv_find(void)
{
    unsigned name = cur_tex2d[cur_unit & 15u];
    int i;
    for (i = 0; i < VIVMAX; i++)
        if (viv_tab[i].used && viv_tab[i].name == name) return &viv_tab[i];
    return 0;
}

/* item 67: the same lookup by an explicit name (the last bind on any target). */
static struct viv_reg *viv_find_name(unsigned name)
{
    int i;
    if (!name) return 0;
    for (i = 0; i < VIVMAX; i++)
        if (viv_tab[i].used && viv_tab[i].name == name) return &viv_tab[i];
    return 0;
}

/* item 67: does any buffer this file handed out through glTexDirectVIV
 * change under the game with nobody telling GL? Sampled every 30 frames,
 * ~4096 bytes spread across each buffer, so a frame written into it moves
 * the hash; said once when first seen and for the first twelve changes. */
static void viv_probe_own(void)
{
    static unsigned last_hash[VIVMAX];
    static int primed[VIVMAX], said[VIVMAX];
    int i;
    if (frame_no % 30) return;
    for (i = 0; i < VIVMAX; i++) {
        const unsigned char *b;
        unsigned long n, k, step;
        unsigned h = 2166136261u;
        int nz = 0;
        char m[120];
        if (!viv_tab[i].used || !viv_tab[i].own || !viv_tab[i].ownsz) continue;
        b = viv_tab[i].own; n = viv_tab[i].ownsz;
        step = n / 4096; if (!step) step = 1;
        for (k = 0; k < n; k += step) {
            h = (h ^ b[k]) * 16777619u;
            if (b[k]) nz = 1;
        }
        if (!primed[i]) {
            primed[i] = 1; last_hash[i] = h;
            snprintf(m, sizeof m, "[bridge] item67: texture %04x own buffer "
                     "(%lu bytes) at frame %d: %s\n", viv_tab[i].name, n,
                     frame_no, nz ? "has non-zero bytes" : "all zero");
            say(m);
            continue;
        }
        if (h != last_hash[i]) {
            if (said[i] < 12) {
                said[i]++;
                snprintf(m, sizeof m, "[bridge] item67: texture %04x own "
                         "buffer CHANGED at frame %d (%s)\n", viv_tab[i].name,
                         frame_no, nz ? "non-zero" : "all zero");
                say(m);
            }
            last_hash[i] = h;
        }
    }
}

/* Say each texture's registration ONCE, with its name, so a run can be judged
 * from the log without a screenshot: the menu's DMD texture must appear with
 * its own size and format (1024x256 GL_RGBA = 0x1908) and not the video's
 * 1360x768 0x8fc5. Before the per-texture registry there was only ever one
 * line, and it was always the video's. */
static void viv_said(const struct viv_reg *r, const char *how)
{
    static unsigned said[VIVMAX];
    static const char hx[] = "0123456789abcdef";
    char m[96];
    int i = 0, k;
    const char *p;
    unsigned slot = (unsigned)(r - viv_tab);
    if (slot >= VIVMAX || said[slot] == r->fmt + r->w) return;
    said[slot] = r->fmt + r->w;
    p = "[bridge] item43: texture ";
    while (*p) m[i++] = *p++;
    for (k = 3; k >= 0; k--) m[i++] = hx[(r->name >> (k * 4)) & 0xf];
    m[i++] = ' ';
    for (k = 3; k >= 0; k--) m[i++] = hx[(r->w >> (k * 4)) & 0xf];
    m[i++] = 'x';
    for (k = 3; k >= 0; k--) m[i++] = hx[(r->h >> (k * 4)) & 0xf];
    p = " fmt 0x";
    while (*p) m[i++] = *p++;
    for (k = 3; k >= 0; k--) m[i++] = hx[(r->fmt >> (k * 4)) & 0xf];
    m[i++] = ' ';
    while (*how) m[i++] = *how++;
    m[i++] = '\n';
    m[i] = 0;
    say(m);
}

/* gstvid.c, inside the LD_PRELOADed hwshim.so. Weak so libGLESv2 still loads
 * without it, in which case every frame takes the copying path. */
extern long pad_vid_ring_offset(const void *) __attribute__((weak));

static unsigned viv_frame_bytes(unsigned fmt, unsigned w, unsigned h)
{
    switch (fmt) {
    case PADGL_VIV_I420: case PADGL_VIV_YV12:
    case PADGL_VIV_NV12: case PADGL_VIV_NV21: return w * h * 3u / 2u;
    case PADGL_VIV_YUY2: case PADGL_VIV_UYVY: return w * h * 2u;
    /* NOT ONLY VIDEO. The Vivante direct-texture path takes plain colour
     * formats too, and Jaws LE uses it for GL_RGBA - which is how "unsupported
     * format" became a null buffer and a crash. GL_RGBA and GL_RGB are core GL
     * enums, not Vivante ones, hence the bare numbers. */
    case 0x1908u: return w * h * 4u;                 /* GL_RGBA */
    case 0x1907u: return w * h * 3u;                 /* GL_RGB  */
    default: return 0;
    }
}

void glTexDirectVIVMap(unsigned int target, int w, int h, unsigned int fmt,
                       void **logical, const unsigned int *physical)
{
    struct viv_reg *r = viv_slot();
    caller_note("direct map", (unsigned long)__builtin_return_address(0),
                cur_fbo_shadow, cur_tex2d[cur_unit & 15u], (unsigned)w);
    (void)target; (void)physical;
    if (!r) return;
    r->w = (unsigned)w; r->h = (unsigned)h; r->fmt = fmt;
    r->px = logical ? (const unsigned char *)*logical : 0;
    /* item 51: does this Map adopt a buffer glTexDirectVIV handed out under
     * another name? Then the two names are one memory - record the alias so
     * every emitted bind and attach lands on the canonical texture. */
    r->alias_of = 0;
    if (r->px) {
        int i;
        for (i = 0; i < VIVMAX; i++)
            if (viv_tab[i].used && &viv_tab[i] != r
                && viv_tab[i].own && viv_tab[i].own == (unsigned char *)r->px) {
                r->alias_of = viv_tab[i].name;
                say("[bridge] item51: Map adopts an allocated buffer - "
                    "texture aliased to its render target\n");
                break;
            }
    }
    viv_said(r, "map");
    /* Vivante's Map hands the CALLER an address to write into. This caller
     * already has its frame at the address it passed in, so *logical is left
     * exactly as it came - overwriting it would point the game at nothing. */
}

/* glTexDirectVIV ALLOCATES; glTexDirectVIVMap ADOPTS. Forwarding one to the
 * other looks harmless and is not, because the difference is which direction
 * `logical` goes:
 *
 *   Map(...,  void **logical, ...)   the app OWNS the buffer and passes it IN
 *   VIV(...,  void **logical)        the DRIVER allocates and writes it OUT
 *
 * This used to call Map, which reads *logical and never writes it. An app that
 * calls glTexDirectVIV gets back whatever was already in its pointer variable -
 * a null - and then copies a frame into it. That is precisely how Jaws LE died:
 * memmove with a null destination, from a virtual "ensure capacity" at
 * vtable+8 that returned without setting the buffer at this+32. The pointer it
 * was waiting for was this function's to provide.
 *
 * One buffer, grown as needed and reused: the extension's contract is that the
 * texture keeps the allocation until the target is respecified, and a video
 * frame arrives 30 times a second. */
void glTexDirectVIV(unsigned int target, int w, int h, unsigned int fmt,
                    void **logical)
{
    /* ★ ITEM 43, THE CO-DEFECT, and it is the same mistake as the registration:
     * this buffer used to be ONE `static` for the whole process. There is
     * exactly one call site for this function in the entire game binary -
     * 0x4da060, inside Texture::Texture - so that single buffer was serving
     * EVERY allocating texture the game builds, including the DMD's 1024x256
     * RGBA (1 MiB) and the presenter's 1360x768 RGBA (4 MiB). Whichever was
     * constructed second resized the buffer under the first, and both then
     * memmoved their pixels into the same bytes. The extension's contract is
     * that a texture keeps ITS allocation until the target is respecified, so
     * the allocation belongs in the texture's slot. */
    struct viv_reg *r = viv_slot();
    unsigned need = viv_frame_bytes(fmt, (unsigned)w, (unsigned)h);

    (void)target;
    caller_note("direct alloc", (unsigned long)__builtin_return_address(0),
                cur_fbo_shadow, cur_tex2d[cur_unit & 15u], (unsigned)w);
    if (logical) *logical = 0;
    if (!r) return;
    if (!need) {
        /* SAY WHICH FORMAT. "unsupported" on its own cost a whole run: Jaws
         * does call this, so the entry point was right and the only thing left
         * to learn was the four hex digits this did not print. */
        static int moaned;
        if (!moaned) {
            static const char hx[] = "0123456789abcdef";
            char m[64];
            int i = 0, k;
            const char *p = "[bridge] glTexDirectVIV: unsupported format 0x";
            moaned = 1;
            while (*p) m[i++] = *p++;
            for (k = 7; k >= 0; k--) m[i++] = hx[(fmt >> (k * 4)) & 0xf];
            p = ", no buffer given\n";
            while (*p) m[i++] = *p++;
            m[i] = 0;
            say(m);
        }
        return;
    }
    if (need > r->ownsz) {
        /* mmap rather than malloc: this file is the guest's libGLESv2 and does
         * not link an allocator of its own. Anonymous, private, and never
         * freed - there is one of these per texture size for the life of the
         * process, and a leak of one frame buffer is not a leak worth code. */
        void *p = mmap(0, need, 3 /*RW*/, 0x22 /*ANON|PRIVATE*/, -1, 0);
        if (!p || p == (void *)-1) {
            say("[bridge] glTexDirectVIV: could not allocate a frame buffer\n");
            return;
        }
        r->own = (unsigned char *)p;
        r->ownsz = need;
    }
    if (logical) *logical = r->own;
    r->w = (unsigned)w; r->h = (unsigned)h; r->fmt = fmt; r->px = r->own;
    viv_said(r, "alloc");
}

void glTexDirectInvalidateVIV(unsigned int target)
{
    /* ★ ITEM 43: send THIS texture's registration, or nothing. There is
     * deliberately no fallback to "whatever registered last" - that fallback,
     * in the shape of a single process-global, IS the bug this function spent a
     * week causing, and a silent one would put it straight back. A miss says so
     * once and sends nothing, which is this file's standing rule: anything not
     * implemented fails loudly. */
    struct viv_reg *r = viv_find();
    unsigned int a[6];
    unsigned int bytes;
    long off = -1;
    (void)target;
    caller_note("direct invalidate", (unsigned long)__builtin_return_address(0),
                cur_fbo_shadow, cur_tex2d[cur_unit & 15u], r ? r->w : 0);
    if (!r) {
        /* item 67: name the miss, keep counting, and try the last bind on
         * ANY target before giving up - a bind through GL_TEXTURE_EXTERNAL
         * or a target the 2D shadow above does not follow lands here. */
        static int misses;
        struct viv_reg *alt = viv_find_name(last_bind_id);
        misses++;
        if (misses <= 8 || misses % 3000 == 0) {
            char m[220];
            int n, i;
            n = snprintf(m, sizeof m, "[bridge] item67: Invalidate #%d on "
                         "unregistered tex %u (unit %u; last bind target 0x%x "
                         "tex %u; registered:", misses,
                         cur_tex2d[cur_unit & 15u], cur_unit, last_bind_t,
                         last_bind_id);
            for (i = 0; i < VIVMAX && n > 0 && n < (int)sizeof m - 24; i++)
                if (viv_tab[i].used)
                    n += snprintf(m + n, sizeof m - (unsigned long)n, " %u",
                                  viv_tab[i].name);
            if (n > 0 && n < (int)sizeof m - 40)
                snprintf(m + n, sizeof m - (unsigned long)n, ")%s\n",
                         alt ? " - using the last-bound name"
                             : " - sending nothing");
            say(m);
        }
        if (!alt) return;
        r = alt;
    }
    if (!r->px || !r->w || !r->h) return;
    bytes = viv_frame_bytes(r->fmt, r->w, r->h);
    if (!bytes) {
        static int moaned;
        if (!moaned) { moaned = 1; say("[bridge] unsupported glTexDirectVIV format\n"); }
        return;
    }
    if (pad_vid_ring_offset) off = pad_vid_ring_offset(r->px);
    a[0] = r->w; a[1] = r->h; a[2] = r->fmt;
    if (off >= 0) {
        /* The pixels are already in a block the host has open. Send six words. */
        a[3] = PADGL_SRC_VIDSHM; a[4] = (unsigned)off; a[5] = bytes;
        emit(PADGL_TEXDIRECT, a, sizeof a, 0, 0);
        vidref_note(off);                              /* PAD-617 */
    } else {
        a[3] = PADGL_SRC_INLINE; a[4] = 0; a[5] = bytes;
        emit(PADGL_TEXDIRECT, a, sizeof a, r->px, bytes);
    }
}

/* Name lookup for libEGL's eglGetProcAddress. The GL state lives in this
 * library, so the resolution has to happen here too. */
void *pad_gl_proc(const char *name)
{
    if (!name) return 0;
    if (!strcmp(name, "glTexDirectVIVMap"))        return (void *)glTexDirectVIVMap;
    if (!strcmp(name, "glTexDirectVIV"))           return (void *)glTexDirectVIV;
    if (!strcmp(name, "glTexDirectInvalidateVIV")) return (void *)glTexDirectInvalidateVIV;
    return 0;
}

int glLineWidth(float w) { (void)w; return 0; }
int glFenceSync(unsigned int a, unsigned int b) { (void)a; (void)b; return 1; }
int glClientWaitSync(int s, unsigned int f, unsigned long long t)
{ (void)s;(void)f;(void)t; return 0x911A; }   /* ALREADY_SIGNALED */
int glDeleteSync(int s) { (void)s; return 0; }
