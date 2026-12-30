/* jjp_vmode.c - a video mode inside a JJP game (PAD-1674, epic PAD-1654; included by jjpmodes.c).
 *
 * A video mode is a small video game on the game's screen, played with the flipper buttons and the cabinet's third
 * button while the ball is held. It is made in the app's Video modes editor (the same document, video_mode.json, and
 * the same engine as on Stern: core/video_mode/engine, linked into this runtime by buildmods.sh) and goes in the mode
 * folder as a mode of its own:
 *
 *     <slug>.mode      its settings, as any mode's (start rules, title...) and `video_mode = <slug>`
 *     <slug>.vmpack    the compiled pack (compiler.py; the engine's vm_load reads it)
 *     <slug>.vmcfg     what the app's build says about it: its pictures, sounds and clips, seed, buttons, pay
 *     <slug>.a<N>.png  each picture and font sheet the engine names, atlas N (straight alpha; Allegro premultiplies)
 *     <slug>.<snd>.wav its sounds (48 kHz, the beds baked to keep their loop), <slug>.quiet.wav the quiet bed
 *     <slug>.v<N>.*    its clips
 *
 * A play, start to finish (one at a time):
 *   start      the mode starts as any of ours does (its start rule, Start mode now); then, on the game's proc thread:
 *              the ball is held where it waits - the game's own BallHolder (a scoop, a VUK) whose switch started it,
 *              or the one `video_hold` names, held through BallHolder::hold - the flippers go dead
 *              (jjpe_flippers_active(false), what a tilt does), the ball search is paused, the mode's clock is held,
 *              the cabinet's third button (`dswitch_action_button`, else `dswitch_start`) is the mode's and the game no
 *              longer sees it. The pictures go to the GPU on the next frames (the play waits for them, 3 s at most).
 *   each tick  the mode's own run proc (~125 a second): the engine steps 60 times a second of wall time (at most 4
 *              a tick), its buttons the flipper buttons as the game reads them (jjpe_is_left/right_flipper_pressed)
 *              and the third button's level; its sound cues play through the game's own sound engine (our files as
 *              SoundEffects of the game's; the beds as the game's music, our rule heading its music list); a clip
 *              card plays the clip full screen through the game's FFmpeg and tells the engine when it ended.
 *   each frame al_flip_display: the newest draw list, the 1360x768 stage fitted to the display at a uniform scale and
 *              centred (bars filled with the stage's colour when it covers the game; over the game when it does not),
 *              drawn in list order with the engine's own premultiplied blending; every GPU state put back.
 *   the end    the flow is won or lost: what it pays (`pay` in the vmcfg: score_scale x the engine's score, at least
 *              its floor) is scored through the game's own scoring, then the mode ends with why = "won" or "lost"
 *              (its code's end() reads jm_video_outcome / jm_video_score), the flippers come back, the ball is
 *              released (BallHolder::release: the game kicks it out), the ball search goes on, the music hands back.
 *   from outside  a tilt (the game's HookTilt_), the ball's end, the game's end, the game ending the mode: every one
 *              ends the play with the same clean-up, the flippers left to the game.
 *
 * The log says each part; its end line is the native runner's own (vmrun), so a run on the machine is compared with
 * the desk's and the app's step for step:
 *     vm <slug>: END steps=N hash=H outcome=O score=S (why)
 *
 * For the emulator proof only (a folder the rig makes, $JJP_MODS_VM_DIR, default /tmp/padmodes/vm; never on a machine):
 *   <slug>.start   Start mode now: raises the mode's start (it begins at the next free moment in a game)
 *   <slug>.stop    ends the play
 *   <slug>.replay  "seed S level L offset O": the play takes its buttons, the clip-ended bit too, from <slug>.inputs
 *                  (one byte a step, the app player's recording) instead of the cabinet
 *   <slug>.holds   step numbers: the engine stops before stepping past each ("vm <slug>: held at step N") until
 *                  <slug>.go appears; the list stays on the glass for a frame grab
 */

#include "vm_engine.h"

#define VMJ_ATLAS_MAX 1100        /* pictures from 0, font sheets from 1000 (compiler.FONT_ATLAS_BASE) */
#define VMJ_PICS 160              /* picture and font sheet files a video mode carries */
#define VMJ_STEPS_PER_TICK 4
#define VMJ_PICS_WAIT_MS 3000
#define VMJ_CLIP_START_MS 3000
/* PAD-1849 (Stern's PAD-1835): won or lost, the play's last frame stays this long with the points it paid over it
 * ("TOTAL" and the number) before the mode ends and the game has its screen back; the band fades in */
#define VMJ_TOTAL_MS 3000
#define VMJ_TOTAL_FADE_MS 250
#define VMJ_NO_FILE_CLIP_STEPS 120
#define VMJ_REPLAY_CAP 65536
#define VMJ_HOLDS_MAX 32
#define VMJ_HOLDERS 16

#define AL_MEMORY_BITMAP 0x1
#define AL_MIN_LINEAR 0x40
#define AL_MAG_LINEAR 0x80

enum { VS_NONE, VS_CALL, VS_CALLOUT, VS_BED };

typedef struct vmode {
    char slug[64], title[64];
    uint8_t *pack; long npack;
    unsigned seed;
    int wait_banner;                     /* PAD-1801: the vmcfg's wait_banner 1: the banner while it waits */
    long long pay_scale, pay_floor, pay_start;
    char action[64];                     /* the third button's switch, as the build named it for this title */
    char hold[64];                       /* video_hold: a BallHolder's global, "none", or "" (the start switch's) */
    int npic; struct { int atlas, nearest; char file[96]; void *mem, *bmp; int w, h; } pic[VMJ_PICS];
    int nsnd; struct { int role; char file[96]; void *se; } snd[VM_MAX_SOUNDS];
    char quiet[96]; void *quiet_se;
    char clip[VM_MAX_CLIPS][96], clip_wav[VM_MAX_CLIPS][96];   /* a clip's file, and its own sound (the build's WAV) */
    void *clip_se[VM_MAX_CLIPS];
    int loaded;                          /* 1 = its pictures are in memory (the loader thread) */
} vmode_t;

static vmode_t vmodes[MAX_MODES];
static int nvmodes;

/* the one play */
static vm_engine vme;
static struct {
    volatile int on;
    volatile int waiting;                /* PAD-1785: begun, the flippers the player's until a holder has the ball */
    volatile int prompt_up;              /* PAD-1801: 1 the SHOOT THE SCOOP banner is up, -1 waiting without one */
    pm_t *m; vmode_t *v;
    long began, t0, last_check, last_search, stat_t;
    unsigned long steps, stat_steps, behind, max_n, nchg, draws;
    double draw_ms, draw_max, step_ms, step_max;
    int pics_ready, finished, outcome, flippers_off, started, probe;
    long long score, paid;
    void *holder, *holder_coil; char holder_name[64]; int coil_was, coil_fires, holder_kicker; volatile int kicks_kept; int kick_n;
    int act_si; volatile int act_down, act_pressed; unsigned act_calls; long act_at;
    int edges; unsigned char flags_was;  /* the third button's dispatch made to report releases too (no level read) */
    uint32_t last_in;
    /* the clip the engine asked for */
    int clip; volatile int clip_ours; long clip_ms; uint32_t clip_step; struct video *clip_v; volatile int clip_kill;
    /* the proof's replay and holds */
    unsigned char rec[VMJ_REPLAY_CAP]; unsigned long nrec, hold[VMJ_HOLDS_MAX]; int replay, nhold, held;
    /* the bed playing (index into v->snd, -1 quiet) */
    int bed;
    const char *end_why;
    long total_at; long long total_pts; const char *total_word;   /* PAD-1849: its total on the glass (when; 0 not) */
} vmp = { .clip = -1, .act_si = -1, .bed = -1 };
/* what the last play gave, for the mode's code (jm_video_outcome / jm_video_score) */
static struct { pm_t *m; int outcome; long long score, paid; } vm_last = { NULL, -1, 0, 0 };

static pthread_mutex_t vm_mu = PTHREAD_MUTEX_INITIALIZER;   /* the engine's list: stepped on the proc thread, drawn on the render thread */
static pm_vm_list vm_front;                                   /* the render thread's copy */
static uint32_t vm_drawn_step = 0xffffffffu;

static int (*vm_flip_l)(void), (*vm_flip_r)(void), (*vm_act_held)(void);
static void (*vm_search_pause)(void);
static void (*vm_bh_hold)(void *), (*vm_bh_release)(void *);
static void *(*vm_clone)(void *);
static void (*vm_hold_drawing)(int);
static void (*vm_draw_region)(void *, float, float, float, float, ALLEGRO_COLOR, float, float, float, float, float, float,
                              float, int);
static int vm_nholders; static struct { char name[64], sw[64], coil[64]; void *o, *coil_o; int kicker; } vm_holders[VMJ_HOLDERS];
static uintptr_t vm_bh_vt;
static void vm_edges(int on);

/* a whole number (no strtol: glibc 2.38+ headers name __isoc23_strtol, which the game's glibc lacks) */
static long long vm_num(const char *p, char **end)
{
    long long v = 0; int neg = 0;
    while (*p == ' ' || *p == '\t') p++;
    if (*p == '-') { neg = 1; p++; }
    while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
    if (end) *end = (char *)p;
    return neg ? -v : v;
}
static const char *vm_dir(void)
{
    const char *d = getenv("JJP_MODS_VM_DIR");
    return d && *d ? d : "/tmp/padmodes/vm";
}
static int vm_file(const vmode_t *v, const char *ext, char *out, size_t n)
{
    return snprintf(out, n, "%s/%s.%s", vm_dir(), v->slug, ext) < (int)n;
}
/* a trigger file of the proof: there (and taken away), or not */
static int vm_trigger(const vmode_t *v, const char *ext)
{
    char p[700];
    if (!vm_file(v, ext, p, sizeof p) || access(p, F_OK)) return 0;
    unlink(p);
    return 1;
}
static long vm_read_file(const char *path, void *buf, long cap)
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    long n = (long)fread(buf, 1, (size_t)cap, f);
    fclose(f);
    return n;
}

/* ---- loading: the .mode key, its vmcfg and pack ------------------------------------------------------------------ */
static vmode_t *vm_of(const pm_t *m) { return m->vm_idx > 0 ? &vmodes[m->vm_idx - 1] : NULL; }
static int vm_playing(const pm_t *m) { return vmp.on && !vmp.waiting && vmp.m == m; }
static int vmp_on_any(void) { return vmp.on && !vmp.waiting; }

static void vmj_key(pm_t *m, const char *k, const char *v)
{
    if (!strcmp(k, "video_mode")) {
        if (!m->vm_idx) {
            if (nvmodes >= MAX_MODES) { lg("%s: too many video modes", m->file); return; }
            m->vm_idx = ++nvmodes;
        }
        snprintf(vmodes[m->vm_idx - 1].slug, sizeof vmodes[0].slug, "%s", v);
    } else if (!strcmp(k, "video_hold")) {
        if (!m->vm_idx) { if (nvmodes >= MAX_MODES) return; m->vm_idx = ++nvmodes; }
        snprintf(vmodes[m->vm_idx - 1].hold, sizeof vmodes[0].hold, "%s", v);
    }
}

static char *vm_word(char **p)
{
    char *s = *p;
    while (*s == ' ' || *s == '\t') s++;
    if (!*s) { *p = s; return s; }
    char *e = s;
    while (*e && *e != ' ' && *e != '\t') e++;
    if (*e) *e++ = 0;
    *p = e;
    return s;
}

/* <slug>.vmcfg and <slug>.vmpack, at the mode's load (the folder's files: nothing of the game's yet). 0 = refused. */
static int vm_load_files(pm_t *m)
{
    vmode_t *v = vm_of(m);
    if (!v) return 1;
    if (!*v->slug) { lg("%s: video_hold without video_mode: ignored", m->file); m->vm_idx = 0; return 1; }
    char path[700], line[400];
    snprintf(path, sizeof path, "%s/%s.vmcfg", moddir, v->slug);
    FILE *f = fopen(path, "r");
    if (!f) { lg("%s: FAIL - video mode %s: no %s.vmcfg in the mode folder (build it in the app)", m->file, v->slug, v->slug); return 0; }
    v->seed = 1; v->pay_scale = 1; v->npic = v->nsnd = 0; v->wait_banner = 0;
    for (int i = 0; i < VM_MAX_SOUNDS; i++) v->snd[i].role = VS_NONE;
    while (fgets(line, sizeof line, f)) {
        char *p = line, *e = line + strlen(line);
        while (e > line && (e[-1] == '\n' || e[-1] == '\r')) *--e = 0;
        char *k = vm_word(&p);
        if (!*k || *k == '#') continue;
        if (!strcmp(k, "title")) { while (*p == ' ') p++; snprintf(v->title, sizeof v->title, "%s", p); }
        else if (!strcmp(k, "seed")) v->seed = (unsigned)vm_num(vm_word(&p), NULL);
        else if (!strcmp(k, "wait_banner")) v->wait_banner = vm_num(vm_word(&p), NULL) != 0;
        else if (!strcmp(k, "action")) snprintf(v->action, sizeof v->action, "%s", vm_word(&p));
        else if (!strcmp(k, "pay")) {
            v->pay_scale = vm_num(vm_word(&p), NULL); v->pay_floor = vm_num(vm_word(&p), NULL);
            v->pay_start = vm_num(vm_word(&p), NULL);
        } else if (!strcmp(k, "pic") && v->npic < VMJ_PICS) {
            int a = (int)vm_num(vm_word(&p), NULL);
            char *fn = vm_word(&p), *fl = vm_word(&p);
            if (a < 0 || a >= VMJ_ATLAS_MAX || !*fn) continue;
            v->pic[v->npic].atlas = a; v->pic[v->npic].nearest = !strcmp(fl, "nearest");
            snprintf(v->pic[v->npic].file, sizeof v->pic[0].file, "%s", fn);
            v->npic++;
        } else if (!strcmp(k, "sound")) {
            int i = (int)vm_num(vm_word(&p), NULL);
            char *role = vm_word(&p), *fn = vm_word(&p);
            if (i < 0 || i >= VM_MAX_SOUNDS || !*fn) continue;
            v->snd[i].role = !strcmp(role, "bed") || !strcmp(role, "music") ? VS_BED : !strcmp(role, "callout") ? VS_CALLOUT : VS_CALL;
            snprintf(v->snd[i].file, sizeof v->snd[0].file, "%s", fn);
            if (i >= v->nsnd) v->nsnd = i + 1;
        } else if (!strcmp(k, "quiet")) snprintf(v->quiet, sizeof v->quiet, "%s", vm_word(&p));
        else if (!strcmp(k, "clip")) {
            int i = (int)vm_num(vm_word(&p), NULL);
            char *fn = vm_word(&p), *wav = vm_word(&p);
            if (i >= 0 && i < VM_MAX_CLIPS) {
                snprintf(v->clip[i], sizeof v->clip[0], "%s", fn);
                snprintf(v->clip_wav[i], sizeof v->clip_wav[0], "%s", wav);
            }
        }
    }
    fclose(f);
    snprintf(path, sizeof path, "%s/%s.vmpack", moddir, v->slug);
    f = fopen(path, "rb");
    if (!f) { lg("%s: FAIL - video mode %s: no %s.vmpack (build it in the app)", m->file, v->slug, v->slug); return 0; }
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    v->pack = n > 0 ? malloc((size_t)n) : NULL;
    if (!v->pack || (long)fread(v->pack, 1, (size_t)n, f) != n) { fclose(f); lg("%s: FAIL - %s.vmpack did not read", m->file, v->slug); return 0; }
    fclose(f);
    v->npack = n;
    int err = vm_load(&vme, v->pack, (uint32_t)n);       /* the pack checked now: a broken one never starts */
    if (err) { lg("%s: FAIL - video mode %s: the engine refused its pack (%d at word %d)", m->file, v->slug, err, (int)vme.err_at); return 0; }
    if (!*v->title) snprintf(v->title, sizeof v->title, "%s", m->title);
    lg("%s: video mode %s - %s, %ld bytes of pack, %d phase(s), %d picture file(s), %d sound(s), seed %u, pays %lld x its score"
       " (at least %lld, %lld to start)", m->file, v->slug, v->title, n, (int)vme.doc.nphase, v->npic, v->nsnd, v->seed,
       v->pay_scale, v->pay_floor, v->pay_start);
    m->panel = 3;                         /* the video mode is its screen: no panel of ours */
    if (m->cooldown_s < 5) m->cooldown_s = 5;   /* its ball leaving the holder it played in never starts it again */
    return 1;
}

/* ---- at install: the game's pieces a play uses --------------------------------------------------------------------- */
/* The game's ball devices, each a global of its own: a BallHolder (held through BallHolder::hold / release), or a
 * device whose class has a kick(int) in its vtable - every MultiballDevice (the VUKs, the scoops, the locks, the
 * trough and the shooter lane: VUK, VUKEjectTV, Autoplunger... on Wonka). A kicker is held by a gate in its class's
 * kick slot (the hold gate's way of changing a slot, no game code patched): while a play holds that device, a kick the
 * game asks for is kept, and made when the play ends, so the ball leaves as the game meant it to, only later. */
static struct { uintptr_t *vt; int slot; uintptr_t orig; } vm_kvts[VMJ_HOLDERS];
static int vm_nkvts;
static long vm_kick_gate(void *self, int n);
/* PAD-1971: a mode's held ball (hold_ball, jm_hold_ball), on the same kick gates: see "a held ball" below */
static struct {
    int on; pm_t *m; long since, last_search; int act_si; unsigned presses;
    int nkept; struct { void *o; int n; } kept[VMJ_HOLDERS];
} hb = { .act_si = -1 };
static int hb_keep(void *self, int n);
static const char *hb_name(void *o);
/* PAD-2070: a mode's multiball, watched (see "a mode's multiball, watched" below): m set while the mode that served it
 * runs; the watch thread keeps lane_at (when a ball came to the shooter lane, 0 while it is empty) */
static struct {
    pm_t *volatile m;
    char name[96];
    void *plunger; char plunger_name[64];
    const volatile uint8_t *lane; char lane_name[64];
    volatile long lane_at;
    int ncoils; struct { void *o; char name[64]; } coils[4];   /* the trough's and the auto plunger's coils */
    volatile long launched_at; int tries, fault, launches;
} mbw;
/* PAD-1996: a kick kept and the hold letting go on another thread: under hb_mu, so a
 * kick is either kept before the release makes the kept kicks, or goes to the game */
static pthread_mutex_t hb_mu = PTHREAD_MUTEX_INITIALIZER;
/* PAD-1996: every kick the game makes of a ball device, counted, so a mode's
 * multiball can say whether the game asked its trough for the balls */
static struct { void *o; volatile unsigned n, base; } vm_kicks[VMJ_HOLDERS];
static int vm_nkicks;
static void vm_kick_count(void *self)
{
    int k;
    for (k = 0; k < vm_nkicks && vm_kicks[k].o != self; k++) {}
    if (k == vm_nkicks) { if (k >= VMJ_HOLDERS) return; vm_kicks[k].o = self; vm_nkicks++; }
    __atomic_add_fetch(&vm_kicks[k].n, 1, __ATOMIC_RELAXED);
}
static int vm_sym_is(const void *p, const char *pre, char *out, size_t n)
{
    Dl_info di;
    if (!p || !dladdr(p, &di) || !di.dli_sname || di.dli_saddr != p || strncmp(di.dli_sname, pre, strlen(pre))) return 0;
    snprintf(out, n, "%s", di.dli_sname);
    return 1;
}
static int vm_readable(const void *p) { return p && (uintptr_t)p > 0x10000 && ((uintptr_t)p & 7) == 0; }
static void cb_holders(const char *name, uintptr_t a, size_t sz)
{
    if (vm_nholders >= VMJ_HOLDERS || sz < 32) return;
    uintptr_t vp = *(uintptr_t *)a;
    /* each class once: hundreds of switches and lamps share a vtable, and dladdr is a walk of every symbol */
    static struct { uintptr_t vp; int slot; } seen[1024];
    static int nseen;
    int c, slot = -1, holder = vm_bh_vt && vp == vm_bh_vt;
    for (c = 0; c < nseen && seen[c].vp != vp; c++) {}
    if (c < nseen) { slot = seen[c].slot; if (slot == -2) return; goto known; }
    {
    Dl_info di;
    if (!vp || !dladdr((void *)vp, &di) || !di.dli_sname || strncmp(di.dli_sname, "_ZTV", 4)) {
        if (nseen < 1024) { seen[nseen].vp = vp; seen[nseen++].slot = -2; }
        return;
    }
    if (!holder)
        for (int i = 0; i < 64 && slot < 0; i++) {              /* a kick(int) of its class: VUK::kick, MultiballDevice::kick */
            uintptr_t f = ((uintptr_t *)vp)[i];
            Dl_info fi;
            if (!f || !dladdr((void *)f, &fi)) break;          /* past the vtable's end: not code of any library */
            if (!fi.dli_sname || fi.dli_saddr != (void *)f) continue;
            size_t L = strlen(fi.dli_sname);
            if (L > 7 && !strcmp(fi.dli_sname + L - 7, "4kickEi")) slot = i;
        }
    if (nseen < 1024) { seen[nseen].vp = vp; seen[nseen++].slot = holder || slot >= 0 ? slot : -2; }
    }
known:
    if (!holder && slot < 0) return;
    char swn[64] = "", con[64] = "";
    void *co = NULL;
    for (size_t off = 8; off + 8 <= sz && off < 0x200; off += 8) {     /* its switch (or switches) and its coil */
        void *p = *(void **)(a + off);
        if (!*swn && vm_sym_is(p, "switch_", swn, sizeof swn)) continue;
        if (!*con && vm_sym_is(p, "coil_", con, sizeof con)) { co = p; continue; }
        if (!*swn && vm_readable(p)) {                          /* Switch **: its first switch */
            Dl_info pi;
            if (dladdr(p, &pi) && pi.dli_fbase) vm_sym_is(*(void **)p, "switch_", swn, sizeof swn);
        }
    }
    if (!holder && !*swn) return;                               /* a kicker with no switch of its own: not a place */
    if (slot >= 0) {
        int k;
        for (k = 0; k < vm_nkvts && vm_kvts[k].vt != (uintptr_t *)vp; k++) {}
        if (k == vm_nkvts && k < VMJ_HOLDERS) {
            uintptr_t *s = (uintptr_t *)vp + slot;
            vm_kvts[k].vt = (uintptr_t *)vp; vm_kvts[k].slot = slot; vm_kvts[k].orig = *s;
            if (store_slot(s, (uintptr_t)vm_kick_gate)) vm_nkvts++;
            else { lg("video modes: %s's kick could not be gated (its vtable is not writable)", name); return; }
        }
    }
    snprintf(vm_holders[vm_nholders].name, sizeof vm_holders[0].name, "%s", name);
    snprintf(vm_holders[vm_nholders].sw, sizeof vm_holders[0].sw, "%s", swn);
    snprintf(vm_holders[vm_nholders].coil, sizeof vm_holders[0].coil, "%s", con);
    vm_holders[vm_nholders].o = (void *)a; vm_holders[vm_nholders].coil_o = co;
    vm_holders[vm_nholders].kicker = !holder;
    vm_nholders++;
}

/* ---- the holes give the ball back while a mode of ours holds the game off (PAD-2445) --------------------------------
 * A ball device's own proc settles the ball (MultiballDevice::settle, about half a second), then asks prekick(int) and
 * kicks.  A hole's class has a prekick of its own that waits for the game's shows, a proc_sleep(1) at a time, up to 16 s
 * on Godfather and 60 s on Guns N' Roses: right in the game's play, dead time in ours.  So that prekick runs in a proc
 * of its own here and the device's proc waits for it: as long as it takes in the game's own play, PK_CAP ticks at most
 * once a mode of ours holds the game off.  Then it is killed and the kick goes.  The settle is the game's.  A ball a mode
 * holds (hold_ball) or a video mode plays with stays: their gate is the kick's, after this one.
 * The trough and the plungers wait for other things and are left alone.  Each ball's time in a hole is logged. */
#define PK_CAP   112                   /* 0.9 s at 125 ticks a second: with the settle, about 1.5 s in the hole */
#define PK_TENTHS ((PK_CAP * 10 + PROC_TICKS / 2) / PROC_TICKS)
#define PK_PLAIN 50                    /* no proc could be made for it: no prekick, a short wait */
#define PK_IDS   0x7e80                /* our modes' procs end at 0x7e48 */
#define PK_N     8
static void (*p_kill)(unsigned);
static struct { uintptr_t *vt; int slot, sslot; uintptr_t orig, sorig; int plain; } pk_vts[VMJ_HOLDERS];
static int pk_nvts;
static struct { void *o; int n; uintptr_t f; volatile int done; } pkr[PK_N];
static struct { void *o; long in, settled; int asked, capped, held, kept; } dwl[VMJ_HOLDERS];
static int ndwl;
static int dw_of(void *o)
{
    int k;
    for (k = 0; k < ndwl && dwl[k].o != o; k++) {}
    if (k == ndwl) { if (k >= VMJ_HOLDERS) return -1; dwl[k].o = o; ndwl++; }
    return k;
}
static void pk_run(int k)
{
    ((long (*)(void *, int))pkr[k].f)(pkr[k].o, pkr[k].n);
    pkr[k].done = 1;
}
#define PK(i) static void pk_run_##i(unsigned h) { (void)h; pk_run(i); }
PK(0) PK(1) PK(2) PK(3) PK(4) PK(5) PK(6) PK(7)
static void (*const pk_runs[PK_N])(unsigned) = { pk_run_0, pk_run_1, pk_run_2, pk_run_3, pk_run_4, pk_run_5, pk_run_6, pk_run_7 };

/* 1: the wait was cut short */
static int pk_wait(void *self, int n, uintptr_t f)
{
    int k = 0, ticks = 0, held = 0;
    for (k = 0; k < PK_N && pkr[k].o && pkr[k].o != self; k++) {}
    int can = k < PK_N && (p_cret || p_create) && p_kill && p_exists;
    if (can) {
        unsigned id = PK_IDS + (unsigned)k;
        if (p_exists(id) & 0xff) p_kill(id);                       /* this device's last one: its proc was killed under it */
        pkr[k].o = self; pkr[k].n = n; pkr[k].f = f; pkr[k].done = 0;
        can = (p_cret ? p_cret(id, pk_runs[k], 0x7f) : p_create(id, pk_runs[k], 1, 0x7f)) != 0;
        for (int w = 0; can && !pkr[k].done; w++) {
            if (w > 1 && !(p_exists(id) & 0xff)) break;            /* the game killed it: nothing more to wait for */
            p_sleep(1);
            if (!held && holder(0)) held = 1;                      /* a mode may start from this very hole */
            if (held && ++ticks >= PK_CAP && !pkr[k].done) { p_kill(id); return 1; }
        }
        if (can) return 0;
    }
    if (!holder(0)) { ((long (*)(void *, int))f)(self, n); return 0; }
    p_sleep(PK_PLAIN);
    return 1;
}
static long pk_gate(void *self, int n)
{
    uintptr_t *vt = *(uintptr_t **)self; int c;
    for (c = 0; c < pk_nvts && pk_vts[c].vt != vt; c++) {}
    if (c == pk_nvts || !pk_vts[c].orig) return 0;
    int d = dw_of(self);
    if (d >= 0) dwl[d].asked = 1;                                  /* there is a ball, and it is about to go */
    if (pk_vts[c].plain || !p_sleep || !am_proc || !(am_proc() & 0xff)) return ((long (*)(void *, int))pk_vts[c].orig)(self, n);
    int cut = pk_wait(self, n, pk_vts[c].orig);
    if (d >= 0) dwl[d].capped = cut;
    return 0;                                                      /* the device's proc does not read it */
}
static long settle_gate(void *self)
{
    uintptr_t *vt = *(uintptr_t **)self; int c, d = dw_of(self);
    for (c = 0; c < pk_nvts && pk_vts[c].vt != vt; c++) {}
    if (c == pk_nvts || !pk_vts[c].sorig) return 0;
    if (d >= 0 && (!dwl[d].in || now_ms() - dwl[d].settled > 200)) {   /* not a second settle of the same ball */
        dwl[d].in = now_ms(); dwl[d].asked = dwl[d].capped = dwl[d].held = dwl[d].kept = 0;
    }
    if (d >= 0 && holder(0)) dwl[d].held = 1;
    long r = ((long (*)(void *))pk_vts[c].sorig)(self);
    if (d >= 0) dwl[d].settled = now_ms();
    return r;
}
/* the ball leaves: how long it sat, if a mode of ours held the game off meanwhile.  Without a prekick before it (`sure`:
 * our own kick of a locked ball) it is the ball search firing an empty hole: no ball sat there. */
static void dw_out(void *self, int sure)
{
    int d;
    for (d = 0; d < ndwl && dwl[d].o != self; d++) {}
    if (d == ndwl || !dwl[d].in) return;
    if (!dwl[d].asked && !sure) return;
    pm_t *m = holder(0);
    long t = now_ms() - dwl[d].in;
    if (m || dwl[d].held)
        lg("\"%s\": %s gave the ball back after %ld.%02ld s%s%s", m ? m->name : "a mode of ours", hb_name(self), t / 1000, t % 1000 / 10,
           dwl[d].capped ? " (the game was still waiting; let go at the cap)" : "", dwl[d].kept ? " (held by the mode)" : "");
    dwl[d].in = 0;
}
static void dw_kept(void *self)
{
    for (int d = 0; d < ndwl; d++) if (dwl[d].o == self) dwl[d].kept = 1;
}
static void pk_install(void)
{
    if (!hold_wanted || pk_nvts) return;
    int ps = byte_off_in("_ZTV15MultiballDevice", "_ZN15MultiballDevice7prekickEi");
    int ss = byte_off_in("_ZTV15MultiballDevice", "_ZN15MultiballDevice6settleEv");
    uintptr_t ti = (uintptr_t)sym("_ZTI15MultiballDevice");
    if (ps < 0 || !ti) { lg("ball places: no MultiballDevice::prekick on this title: a hole kicks out when the game lets it"); return; }
    uintptr_t skip[4] = { (uintptr_t)sym("_ZN15MultiballDevice7prekickEi"), (uintptr_t)sym("_ZN6Trough7prekickEi"),
                          (uintptr_t)sym("_ZN9TroughJam7prekickEi"), (uintptr_t)sym("_ZN11Autoplunger7prekickEi") };
    p_kill = (void (*)(unsigned))sym("_Z12proc_kill_idj");
    if (!p_sleep || !p_exists) proc_api();
    char l[400] = ""; size_t o = 0; int gated = 0;
    for (int k = 0; k < vm_nkvts && pk_nvts < VMJ_HOLDERS; k++) {
        uintptr_t vt = (uintptr_t)vm_kvts[k].vt;
        const char *cn = class_name(vt);
        if (!derives(vm_kvts[k].vt[-1], ti, 0) || strstr(cn, "lunger")) continue;
        uintptr_t *s = (uintptr_t *)(vt + (size_t)ps), *z = ss >= 0 ? (uintptr_t *)(vt + (size_t)ss) : NULL;
        if (*s == skip[1] || *s == skip[2] || *s == skip[3]) continue;
        int c = pk_nvts++;
        pk_vts[c].vt = vm_kvts[k].vt;
        if (z) { pk_vts[c].sorig = *z; if (!store_slot(z, (uintptr_t)settle_gate)) pk_vts[c].sorig = 0; }
        pk_vts[c].orig = *s;
        pk_vts[c].plain = *s == skip[0];                           /* the engine's own waits for nothing: only noted */
        if (!store_slot(s, (uintptr_t)pk_gate)) { pk_vts[c].orig = 0; continue; }
        if (pk_vts[c].plain) continue;
        gated++;
        if (o < sizeof l - 70) o += (size_t)snprintf(l + o, sizeof l - o, " %s", cn);
    }
    lg("ball places: %d class(es) of hole kick out at most %d.%d s after the ball settles while a mode of ours holds the game%s%s%s", gated,
       PK_TENTHS / 10, PK_TENTHS % 10, gated ? ":" : "", l,
       p_kill && (p_cret || p_create) ? "" : " (no proc_create or proc_kill_id: the game's wait is skipped instead)");
}

/* every device's kick, while no play holds it: the game's own, as it was (kick(int): the argument is an int, so
 * only its low 32 bits mean anything) */
static long vm_kick_gate(void *self, int n)
{
    uintptr_t *vt = *(uintptr_t **)self;
    uintptr_t orig = 0;
    for (int k = 0; k < vm_nkvts; k++) if (vm_kvts[k].vt == vt) { orig = vm_kvts[k].orig; break; }
    if (mbw.m)                                          /* PAD-2070: every kick the game asks for in a mode's multiball */
        lg("\"%s\" multiball: the game asked %s to kick (%d)%s; %d ball(s) in play", mbw.name, hb_name(self), n,
           hb.on ? ", kept while the ball is held" : vmp.on && vmp.holder == self ? ", kept for the video mode's play" : "",
           balls_in_play ? balls_in_play() : -1);
    if (hb.on && hb_keep(self, n)) { dw_kept(self); return 1; }    /* PAD-1971: no ball moves */
    if (bsv_kick(self)) return 1;                       /* PAD-2743: a saved ball the player launches */
    if (vmp.on && vmp.holder == self) {
        vmp.kicks_kept++;
        if (n > vmp.kick_n) vmp.kick_n = n;
        if (vmp.kicks_kept <= 4) lg("vm %s: the game asked %s to kick (%d): kept until the play ends", vmp.v->slug, vmp.holder_name, n);
        return 1;
    }
    dw_out(self, 0);
    vm_kick_count(self);
    if (self == mbw.plunger) mbw.launched_at = now_ms();        /* PAD-2437: the game launched it itself */
    return orig ? ((long (*)(void *, int))orig)(self, n) : 0;
}
static void vm_kick_now(void *self, int n)
{
    if (self == mbw.plunger) mbw.launched_at = now_ms();
    uintptr_t *vt = *(uintptr_t **)self;
    dw_out(self, 1);
    vm_kick_count(self);
    for (int k = 0; k < vm_nkvts; k++)
        if (vm_kvts[k].vt == vt) { ((long (*)(void *, int))vm_kvts[k].orig)(self, n); return; }
}

static void vm_tilt_hook(int arg);
/* the ball places and their kick gates: for a video mode's play, and a mode's held ball (PAD-1971) */
static int hb_installed;
static void hb_install(void)
{
    if (hb_installed) return;
    hb_installed = 1;
    vm_search_pause = (void (*)(void))sym("_Z29ball_search_pause_ball_searchv");
    vm_bh_hold = (void (*)(void *))sym("_ZN10BallHolder4holdEv");
    vm_bh_release = (void (*)(void *))sym("_ZN10BallHolder7releaseEv");
    void *vt = sym("_ZTV10BallHolder");
    vm_bh_vt = vt ? (uintptr_t)vt + 16 : 0;
    walk_dynsym(cb_holders);
    char hl[700] = ""; size_t o = 0;
    for (int i = 0; i < vm_nholders && o < sizeof hl - 80; i++)
        if (vm_holders[i].kicker)
            o += (size_t)snprintf(hl + o, sizeof hl - o, "%s%s (%s, %s)", o ? ", " : "", vm_holders[i].name,
                                  *vm_holders[i].sw ? vm_holders[i].sw : "no switch found", *vm_holders[i].coil ? vm_holders[i].coil : "no coil found");
    lg("ball places: %d, %d kick gate(s), ball search pause %s; the kickers: %s", vm_nholders, vm_nkvts,
       vm_search_pause ? "yes" : "MISSING", *hl ? hl : "none");
    pk_install();                             /* PAD-2445 */
}
static void vm_install(void)
{
    if (!nvmodes) return;
    vm_flip_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    vm_flip_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    vm_clone = sym("al_clone_bitmap");
    vm_hold_drawing = (void (*)(int))sym("al_hold_bitmap_drawing");
    vm_draw_region = gs_real("al_draw_tinted_scaled_rotated_bitmap_region");
    hb_install();
    for (int i = 0; i < npm; i++) {
        vmode_t *v = vm_of(&pms[i]);
        if (!v) continue;
        const char *a = *v->action && sym(v->action) ? v->action : sym("dswitch_action_button") ? "dswitch_action_button" : "dswitch_start";
        if (strcmp(a, v->action)) {
            if (*v->action) lg("%s: video mode %s: no %s on this game: %s is its third button", pms[i].file, v->slug, v->action, a);
            snprintf(v->action, sizeof v->action, "%s", a);
        }
        if (vmp.act_si < 0) vmp.act_si = sw_index(v->action);      /* wrapped below with the shots: the play takes it */
        if (!vm_act_held)                                           /* its level, as the game reads it */
            vm_act_held = (int (*)(void))sym(!strcmp(v->action, "dswitch_start") ? "_Z28jjpe_is_start_button_pressedv"
                                                                                 : "_Z29jjpe_is_action_button_pressedv");
    }
    /* PAD-1800: every ball place's switch wrapped too (below, with the shots), or a play waiting for its ball never
     * sees it land in a holder no mode names as a shot (vm_ball_came is called from on_switch, wrapped switches only).
     * Not the game's own places (system_*, the trough): a drain or a ball in the shooter lane is no place to play from */
    for (int i = 0; i < vm_nholders; i++)
        if (*vm_holders[i].sw && strncmp(vm_holders[i].name, "system_", 7) && !strstr(vm_holders[i].name, "trough"))
            sw_index(vm_holders[i].sw);
    char hl[600] = ""; size_t o = 0;
    for (int i = 0; i < vm_nholders && o < sizeof hl - 80; i++)
        o += (size_t)snprintf(hl + o, sizeof hl - o, "%s%s (%s, %s)", i ? ", " : "", vm_holders[i].name,
                              *vm_holders[i].sw ? vm_holders[i].sw : "no switch found", *vm_holders[i].coil ? vm_holders[i].coil : "no coil found");
    lg("video modes: %d; buttons %s, third button's level %s, flippers off %s, ball search pause %s, ball places %d (%d kick gate(s))%s%s; drawing %s",
       nvmodes, vm_flip_l && vm_flip_r ? "jjpe_is_left/right_flipper_pressed" : "MISSING (no flipper buttons)",
       vm_act_held ? "read by the game" : "from its presses (taps)",
       nflp ? "yes" : "NO", vm_search_pause ? "yes" : "MISSING", vm_nholders, vm_nkvts,
       vm_nholders ? ": " : "", hl, vm_draw_region && vm_clone ? "ok" : "MISSING");
    {   /* <mode folder>/swdump: the game's Switch objects, whole, for working out where a title keeps what */
        char p[600]; snprintf(p, sizeof p, "%s/swdump", moddir);
        static const char *const names[] = { "dswitch_start", "dswitch_action_button", "dswitch_coin_1", "dswitch_enter",
            "dswitch_l_flipper_lo", "dswitch_plumb_tilt", "switch_vuk_tv", "switch_shooter", "switch_target_tv" };
        if (!access(p, F_OK))
            for (size_t i = 0; i < sizeof names / sizeof *names; i++) {
                const unsigned char *o = sym(names[i]);
                if (!o) continue;
                char b[0x68 * 3 + 1]; size_t k = 0;
                for (int j = 0; j < 0x68; j++) k += (size_t)snprintf(b + k, sizeof b - k, "%02x%s", o[j], (j & 7) == 7 ? " " : "");
                lg("swdump %-22s %s", names[i], b);
            }
    }
    if (!hook_add("HookTilt_", (void *)vm_tilt_hook, "pad_video_mode_tilt"))
        lg("video modes: no HookTilt_ list on this game: a tilt ends a play only at the ball's end");
}

/* ---- the pictures: read into memory off the game's threads, sent to the GPU on the render thread ------------------ */
static void *vm_loader(void *arg);
/* the first frame (the render thread: Allegro is up): the pictures are read on a thread of ours */
static void vm_start_loader(void)
{
    static int done;
    if (done || !nvmodes) return;
    done = 1;
    if (!al.ok) al_media_resolve();
    if (!al.ok) { lg("video modes: Allegro bitmap calls missing: no pictures"); return; }
    pthread_t t;
    if (pthread_create(&t, NULL, vm_loader, NULL) == 0) pthread_detach(t);
    else lg("video modes: FAIL - no loader thread: no pictures");
}
static void *vm_loader(void *arg)
{
    (void)arg;
    int (*getf)(void) = sym("al_get_new_bitmap_flags");
    void (*setf)(int) = sym("al_set_new_bitmap_flags");
    void *(*load)(const char *) = sym("al_load_bitmap");
    if (!getf || !setf || !load) { lg("video modes: Allegro's al_load_bitmap missing: no pictures"); return NULL; }
    setf(AL_MEMORY_BITMAP);              /* this thread's own flags: memory bitmaps, premultiplied as Allegro loads */
    for (int i = 0; i < nvmodes; i++) {
        vmode_t *v = &vmodes[i];
        long t = now_ms(); int ok = 0; long bytes = 0;
        for (int k = 0; k < v->npic; k++) {
            char path[700];
            snprintf(path, sizeof path, "%s/%s", moddir, v->pic[k].file);
            v->pic[k].mem = load(path);
            if (!v->pic[k].mem) { lg("video mode %s: Allegro could not read %s", v->slug, path); continue; }
            v->pic[k].w = al.bw(v->pic[k].mem); v->pic[k].h = al.bh(v->pic[k].mem);
            bytes += 4L * v->pic[k].w * v->pic[k].h;
            ok++;
        }
        __atomic_store_n(&v->loaded, 1, __ATOMIC_SEQ_CST);
        if (v->npic) lg("video mode %s: %d of %d picture files in memory (%ld KB as RGBA8) in %ld ms", v->slug, ok,
                        v->npic, bytes / 1024, now_ms() - t);
    }
    return NULL;
}

/* render thread, mu held: a few pictures to the GPU a frame; all there (or none can go) = ready */
static void vm_upload(vmode_t *v)
{
    if (vmp.pics_ready || !__atomic_load_n(&v->loaded, __ATOMIC_SEQ_CST) || !vm_clone) return;
    int fl = al.get_flags(), sent = 0, left = 0;
    for (int k = 0; k < v->npic; k++) {
        if (v->pic[k].bmp || !v->pic[k].mem) continue;
        if (sent >= 2) { left++; continue; }
        al.set_flags(AL_VIDEO_BITMAP | (v->pic[k].nearest ? 0 : AL_MIN_LINEAR | AL_MAG_LINEAR));
        v->pic[k].bmp = vm_clone(v->pic[k].mem);
        if (!v->pic[k].bmp) lg("video mode %s: %s did not go to the GPU", v->slug, v->pic[k].file);
        sent++;
    }
    al.set_flags(fl);
    if (!left) {
        __atomic_store_n(&vmp.pics_ready, 1, __ATOMIC_SEQ_CST);
        lg("vm %s: pictures on the GPU after %ld ms", v->slug, now_ms() - vmp.began);
    }
}
static void vm_free_gpu(vmode_t *v)        /* render thread */
{
    for (int k = 0; k < v->npic; k++)
        if (v->pic[k].bmp) { al_destroy_bitmap_(v->pic[k].bmp); v->pic[k].bmp = NULL; }
}

/* ---- the sounds: made once the game's own are in (media_loader) -------------------------------------------------- */
static void vm_make_sounds(void)
{
    for (int i = 0; i < npm; i++) {
        vmode_t *v = vm_of(&pms[i]);
        if (!v) continue;
        int made = 0, want = 0;
        for (int s = 0; s < v->nsnd; s++) {
            if (v->snd[s].role == VS_NONE) continue;
            char rel[200]; want++;
            snprintf(rel, sizeof rel, "%s", v->snd[s].file);
            v->snd[s].se = make_own_sound(&pms[i], rel, v->snd[s].role == VS_BED ? 1 : pms[i].sound_kind,
                                          v->snd[s].role == VS_BED ? pms[i].music_like : pms[i].sound_like);
            made += v->snd[s].se != NULL;
        }
        if (*v->quiet) v->quiet_se = make_own_sound(&pms[i], v->quiet, 1, pms[i].music_like);
        for (int c = 0; c < VM_MAX_CLIPS; c++)              /* a clip's own sound, played beside its picture */
            if (*v->clip_wav[c]) { want++; v->clip_se[c] = make_own_sound(&pms[i], v->clip_wav[c], pms[i].sound_kind, pms[i].sound_like); made += v->clip_se[c] != NULL; }
        lg("video mode %s: %d of %d sounds made", v->slug, made, want);
    }
}
static int vm_wants_music(void) { return nvmodes > 0; }

/* the bed the game's music is now (our music rule names pms[i].music) */
static void vm_bed(int s, const char *why)
{
    vmode_t *v = vmp.v;
    pm_t *m = vmp.m;
    if (!v || !m) return;
    vmp.bed = s;
    m->music = s >= 0 && s < v->nsnd ? v->snd[s].se : v->quiet_se;
    if (update_music_fn) music_reconsider(why);
}

static void vm_cues(uint32_t step)
{
    vmode_t *v = vmp.v;
    for (int32_t i = 0; i < vme.ncues; i++) {
        const vm_sndcue *c = &vme.cues[i];
        const char *did = "NOT on this machine";
        if (c->op == 0) {                                   /* VM_SND_PLAY */
            void *se = c->sound >= 0 && c->sound < v->nsnd ? v->snd[c->sound].se : NULL;
            if (se && v->snd[c->sound].role == VS_CALL && se_is_playing && (se_is_playing(se) & 0xff)) did = "skipped (still sounding)";
            else if (se) { play(se); did = "played"; }
        } else if (c->op == 1) {                            /* VM_SND_MUSIC */
            vm_bed(c->sound, "a video mode's music");
            did = vmp.m->music ? "the music" : "NOT on this machine";
        } else if (c->op == 2) {
            vm_bed(-1, "a video mode's music stops");
            did = "quiet";
        }
        lg("vm sound: step %lu: cue %d op %d -> %s", (unsigned long)step, (int)c->sound, (int)c->op, did);
    }
}

/* ---- a play -------------------------------------------------------------------------------------------------------- */
/* PAD-1849: n with a comma every three digits */
static void vm_commas(long long n, char *out, size_t room)
{
    char d[32]; size_t i = 0, o = 0, k;
    unsigned long long u = n < 0 ? 0ull - (unsigned long long)n : (unsigned long long)n;
    do { d[i++] = (char)('0' + u % 10u); u /= 10u; } while (u && i < sizeof d);
    if (n < 0 && o + 1 < room) out[o++] = '-';
    for (k = i; k > 0 && o + 1 < room; k--) {
        out[o++] = d[k - 1];
        if (k > 1 && (k - 1) % 3 == 0 && o + 1 < room) out[o++] = ',';
    }
    out[o] = 0;
}

static void vm_say_end(const char *why)
{
    lg("vm %s: END steps=%lu hash=%08lx%08lx outcome=%d score=%ld (%s)", vmp.v->slug, (unsigned long)vme.step_no,
       (unsigned long)(vme.hash >> 32), (unsigned long)(vme.hash & 0xffffffffu), (int)vme.outcome, (long)vme.score, why);
}

static long vm_word_after(const char *line, const char *key, long fallback)
{
    const char *p = strstr(line, key);
    if (!p) return fallback;
    p += strlen(key);
    while (*p == ' ') p++;
    if ((*p < '0' || *p > '9') && *p != '-') return fallback;
    return (long)vm_num(p, NULL);
}

static void vm_read_replay(vmode_t *v, long *seed, long *level, long *offset)
{
    char p[700], line[128];
    vmp.replay = 0; vmp.nrec = 0; vmp.nhold = 0; vmp.held = 0;
    vm_file(v, "replay", p, sizeof p);
    long n = vm_read_file(p, line, sizeof line - 1);
    if (n <= 0) return;
    line[n] = 0;
    *seed = vm_word_after(line, "seed", *seed); *level = vm_word_after(line, "level", *level);
    *offset = vm_word_after(line, "offset", -1);
    vm_file(v, "inputs", p, sizeof p);
    n = vm_read_file(p, vmp.rec, sizeof vmp.rec);
    if (n <= 0) { lg("vm %s: a replay was asked for but %s is not there", v->slug, p); return; }
    vmp.nrec = (unsigned long)n; vmp.replay = 1;
    char holds[600];
    vm_file(v, "holds", p, sizeof p);
    long hn = vm_read_file(p, holds, sizeof holds - 1);
    if (hn > 0) {
        holds[hn] = 0;
        for (char *s = holds; *s && vmp.nhold < VMJ_HOLDS_MAX;) {
            while (*s && (*s < '0' || *s > '9')) s++;
            if (!*s) break;
            vmp.hold[vmp.nhold++] = (unsigned long)vm_num(s, &s);
        }
    }
    lg("vm %s: replay of %lu steps, %d hold(s)", v->slug, vmp.nrec, vmp.nhold);
}

static void *vm_pick_holder(vmode_t *v)
{
    vmp.holder_name[0] = 0; vmp.holder_coil = NULL; vmp.holder_kicker = 0; vmp.kicks_kept = 0; vmp.kick_n = 0;
    if (!strcmp(v->hold, "none")) return NULL;
    for (int i = 0; i < vm_nholders; i++)
        if ((!*v->hold || !strcmp(vm_holders[i].name, v->hold))
            && ((*v->hold && !*vm_holders[i].sw)   /* a named holder with no switch: taken as holding it, as before */
                || (vm_last_sw >= 0 && now_ms() - vm_last_sw_at < 3000 && !strcmp(vm_holders[i].sw, wsw[vm_last_sw].name)))) {
            snprintf(vmp.holder_name, sizeof vmp.holder_name, "%s", vm_holders[i].name);
            vmp.holder_coil = vm_holders[i].coil_o;
            vmp.holder_kicker = vm_holders[i].kicker;
            return vm_holders[i].o;
        }
    return NULL;
}

static long vm_go_seed, vm_go_level;
static void vm_go(vmode_t *v);
/* the mode has just started (start_mode, the game's proc thread): the play begins, or waits for its ball */
static void vm_begin(pm_t *m)
{
    vmode_t *v = vm_of(m);
    if (!v || vmp.on) return;
    if (!v->pack) { lg("vm %s: not started: its pack did not load", v->slug); return; }
    long seed = v->seed, level = 0, offset = -1;
    vm_read_replay(v, &seed, &level, &offset);
    int err = vm_load(&vme, v->pack, (uint32_t)v->npack);
    if (err) { lg("vm %s: not started: the engine refused its pack (%d)", v->slug, err); return; }
    if (offset >= 0) vm_set_audio_offset(&vme, (int32_t)offset);
    else vm_set_audio_offset(&vme, 14);      /* the game's sound engine, as Spike 2's (to measure on a machine) */
    vm_start(&vme, (uint32_t)seed, (int32_t)level);
    pthread_mutex_lock(&vm_mu);
    vm_front.n = 0; vm_drawn_step = 0xffffffffu;
    pthread_mutex_unlock(&vm_mu);
    vmp.m = m; vmp.v = v; vmp.began = vmp.t0 = vmp.stat_t = vmp.last_check = vmp.last_search = now_ms();
    vmp.steps = vmp.stat_steps = vmp.behind = vmp.max_n = vmp.nchg = vmp.draws = 0; vmp.draw_ms = vmp.draw_max = 0; vmp.step_ms = vmp.step_max = 0;
    vmp.pics_ready = v->npic ? 0 : 1; vmp.started = 0; vmp.finished = 0; vmp.outcome = -1; vmp.score = vmp.paid = 0;
    vmp.clip = -1; vmp.clip_ours = 0; vmp.last_in = 0; vmp.act_down = vmp.act_pressed = 0; vmp.end_why = NULL;
    vmp.total_at = 0; vmp.total_pts = 0; vmp.total_word = NULL;
    vmp.bed = -1;
    { char p[600]; snprintf(p, sizeof p, "%s/swprobe", vm_dir()); vmp.probe = !access(p, F_OK); }
    vm_last.m = m; vm_last.outcome = -1; vm_last.score = vm_last.paid = 0;
    vm_go_seed = seed; vm_go_level = level;
    vmp.holder = vm_pick_holder(v);
    vmp.on = 1;
    if (!vmp.holder && strcmp(v->hold, "none") && vm_nholders) {
        /* PAD-1785: started with the ball rolling (a mode's award, a chain, Start mode now): the flippers stay the
         * player's and the game plays on until the ball lands in a holder (vm_ball_came), then the play begins */
        vmp.waiting = 1;
        vmp.prompt_up = 0;
        lg("vm %s: waits for the ball (it is in play): the flippers stay the player's until it lands in %s", v->slug,
           *v->hold ? v->hold : "a ball holder");
        return;
    }
    vm_go(v);
}

/* the ball held, the flippers dead, the ball search waiting: the play from now */
static void vm_go(vmode_t *v)
{
    long seed = vm_go_seed, level = vm_go_level;
    pm_t *m = vmp.m;
    long waited = now_ms() - vmp.began;
    vmp.waiting = 0;
    if (vmp.prompt_up > 0) lg("vm %s: the banner comes down - the play starts", v->slug);
    vmp.prompt_up = 0;
    vmp.began = vmp.t0 = vmp.stat_t = vmp.last_check = vmp.last_search = now_ms();
    if (vmp.holder && !vmp.holder_kicker && vm_bh_hold) vm_bh_hold(vmp.holder);   /* a kicker: its kick gate keeps it */
    vmp.coil_was = vmp.holder_coil ? *(volatile int *)((char *)vmp.holder_coil + COIL_OBJ_STATE) : 0; vmp.coil_fires = 0;
    vmp.flippers_off = 0;
    vmp.flippers_off = fl_set(FL_VIDEO, 1, "a video mode");
    vm_edges(1);
    if (vm_search_pause) vm_search_pause();
    if (v->pay_start > 0) m->total += mode_score(m, v->pay_start);
    m->music = v->quiet_se;                   /* quiet until the engine's first music cue: a bed begins from quiet */
    if (update_music_fn) music_reconsider("a video mode began");
    lg("vm %s: begins - %s, seed %ld level %ld, %d phase(s), %d picture file(s); ball %s; flippers %s; third button %s; %s",
       v->slug, v->title, seed, level, (int)vme.doc.nphase, v->npic,
       vmp.holder ? vmp.holder_name : *v->hold && strcmp(v->hold, "none") ? "NOT held (no such ball holder)" : "not held (no ball holder started it)",
       vmp.flippers_off ? "off" : "LIVE", v->action,
       vmp.replay ? "buttons from the replay" : "the cabinet's buttons");
    if (waited > 50) lg("vm %s: the play starts %ld ms after it began, the ball in %s", v->slug, waited, vmp.holder_name);
}

/* PAD-1785: a switch while a play waits for its ball (on_switch, mu held): a holder's starts the play there */
static void vm_ball_came(int si)
{
    (void)si;                             /* on_switch has made it vm_last_sw */
    if (!vmp.on || !vmp.waiting || !in_game()) return;
    vmp.holder = vm_pick_holder(vmp.v);
    if (vmp.holder) vm_go(vmp.v);
}

static void vm_clip_sound(int clip, int on);
/* every way a play ends comes here (the game's proc thread): nothing of it stays behind */
static void vm_finish(const char *why, int outside)
{
    (void)outside;
    if (!vmp.on) return;
    vmode_t *v = vmp.v; pm_t *m = vmp.m;
    if (vmp.waiting) {                    /* PAD-1785: nothing of the play began */
        vmp.waiting = 0; vmp.on = 0;
        if (vmp.prompt_up > 0) lg("vm %s: the banner comes down - it ended unplayed", v->slug);
        vmp.prompt_up = 0;
        m->ended_at = now_ms() | 1;
        vm_last.outcome = -1;
        lg("vm %s: not played - %s while it waited for the ball (the flippers were never off)", v->slug, why);
        return;
    }
    vm_say_end(why);
    vmp.on = 0;
    vmp.total_at = 0;
    m->ended_at = now_ms() | 1;           /* its cooldown from now: the frame hook that marks a mode's end may be late */
    if (vmp.clip >= 0) vm_clip_sound(vmp.clip, 0);
    vm_edges(0);
    vmp.clip_kill = 1;
    vm_last.outcome = vmp.finished ? vmp.outcome : -1;
    vm_last.score = vme.score; vm_last.paid = vmp.paid;
    if (vmp.holder && vmp.holder_kicker) {      /* the kick the game asked for, made now; none asked: the game kicks later */
        if (vmp.kicks_kept) vm_kick_now(vmp.holder, vmp.kick_n > 0 ? vmp.kick_n : 1);
        lg("vm %s: %s: %d kick(s) the game asked for were kept%s", v->slug, vmp.holder_name, (int)vmp.kicks_kept,
           vmp.kicks_kept ? ", the ball kicked out now" : "");
    } else if (vmp.holder && vm_bh_release) vm_bh_release(vmp.holder);
    /* PAD-2437: always, from outside (a tilt, the ball's end) too: a tilt's dead flippers are the game's own doing, not this byte */
    if (vmp.flippers_off) fl_set(FL_VIDEO, 0, "a video mode's end");
    m->music = NULL;
    if (update_music_fn && music_claimed == (int)(m - pms) + 1) music_reconsider("a video mode ended");
    if (vmp.holder) lg("vm %s: %s's coil was driven %d time(s) by the game during the play", v->slug, vmp.holder_name, vmp.coil_fires);
    lg("vm %s: ended - %s; %s, flippers %s, music handed back after %ld ms; %lu frames drawn, %.3f ms a frame on "
       "average (%.3f the most); an engine step %.3f ms on average (%.3f the most) over %lu steps", v->slug, why, vmp.holder ? "the ball released" : "no ball held",
       !vmp.flippers_off ? "were never off" : "back", now_ms() - vmp.began,
       vmp.draws, vmp.draws ? vmp.draw_ms / vmp.draws : 0.0, vmp.draw_max, vmp.steps ? vmp.step_ms / vmp.steps : 0.0,
       vmp.step_max, vmp.steps);
}

static void vm_tilt_hook(int arg)
{
    (void)arg;
    if (vmp.on) vm_finish("a tilt", 1);
}

/* starts_tick (the game's proc thread, mu held): the proof's files, and every end from outside */
static void vm_watch(void)
{
    if (!nvmodes) return;
    long t = now_ms();
    static long last;
    if (t - last >= 250) {
        last = t;
        for (int i = 0; i < npm; i++) {
            vmode_t *v = vm_of(&pms[i]);
            if (!v) continue;
            if (!vmp.on && vm_trigger(v, "start")) { if (in_game()) raise_start(&pms[i], "Start mode now"); else lg("vm %s: Start mode now: only in a game", v->slug); }
            if (vmp.on && vmp.v == v && vm_trigger(v, "stop")) { vm_finish("stopped by its stop file", 0); end_mode(&pms[i], "its stop file"); }
        }
    }
    if (!vmp.on) return;
    if (!in_game()) { vm_finish("the ball is over (the game left ball in play)", 1); return; }
    if (!running(vmp.m)) vm_finish("the game ended the mode", 1);
}

/* the third button's switch dispatch (its wrapper): while a play is on, the play's and not the game's */
static int vm_swallow(int si, unsigned a)
{
    bsv_press(si);                            /* PAD-2743: watched only, never taken */
    if (hb.on && si == hb.act_si) {           /* PAD-1971: a held ball: its launch button is the mode's */
        if (++hb.presses <= 8) lg("\"%s\": %s pressed while the ball is held: not the game's (dispatch %u)", hb.m->name, wsw[si].name, a);
        return 1;
    }
    if (si != vmp.act_si || !vmp.on || vmp.waiting) return 0;
    vmp.act_calls++;
    if (vmp.edges) vmp.act_down = !vmp.act_down;     /* a press, then its release, then the next press... */
    else vmp.act_down = 1;
    if (vmp.act_down) vmp.act_pressed = 1;
    vmp.act_at = now_ms();
    if (vmp.act_calls <= 16)
        lg("vm %s: third button %s dispatch %u (call %u)%s%s", vmp.v->slug, wsw[si].name, a, vmp.act_calls,
           vmp.edges ? (vmp.act_down ? ": pressed" : ": released") : "",
           vm_act_held ? (vm_act_held() & 0xff ? " (the game reads it held)" : " (the game reads it up)") : "");
    return 1;
}

/* A switch the game dispatches on its close only (Start, Action) reports its release too while a play is on: bit 0 of
 * its dispatch flags (the Switch's +0x20, read off Wonka 03.03: set on the flipper buttons and the VUKs, which the
 * game needs released, clear on Start), restored when the play ends. Used where the game has no level read of it. */
#define VMJ_SW_FLAGS 0x20
static void vm_edges(int on)
{
    if (vmp.act_si < 0) return;
    unsigned char *f = (unsigned char *)wsw[vmp.act_si].obj + VMJ_SW_FLAGS;
    if (on) {
        char p[600]; snprintf(p, sizeof p, "%s/edgeprobe", moddir);
        vmp.edges = 0;
        if (vm_act_held && access(p, F_OK)) return;     /* the game reads its level: nothing to change */
        if ((*f & 0xc0) || !(*f & 0x02)) { lg("vm: %s's dispatch flags %#x are not as on Wonka: presses read as taps", wsw[vmp.act_si].name, *f); return; }
        vmp.flags_was = *f; vmp.edges = 1; vmp.act_down = 0;
        __atomic_store_n(f, (unsigned char)(*f | 1), __ATOMIC_SEQ_CST);
        lg("vm: %s reports its releases while the play is on (dispatch flags %#x -> %#x)", wsw[vmp.act_si].name, vmp.flags_was, *f);
    } else if (vmp.edges) {
        __atomic_store_n(f, vmp.flags_was, __ATOMIC_SEQ_CST);
        vmp.edges = 0;
    }
}
/* its level: the game's own read of the button (jjpe_is_start_button_pressed / jjpe_is_action_button_pressed), else
 * from its dispatch, which comes on its close only: held for the 40 ms after it (a press reads as a tap) */
static int vm_act_level(void)
{
    if (vmp.edges) return vmp.act_down;
    if (vm_act_held) return vm_act_held() & 0xff;
    return vmp.act_calls && now_ms() - vmp.act_at < 40;
}

static uint32_t vm_buttons(int first)
{
    uint32_t in = 0;
    if (vm_flip_l && (vm_flip_l() & 0xff)) in |= VM_IN_LEFT;
    if (vm_flip_r && (vm_flip_r() & 0xff)) in |= VM_IN_RIGHT;
    if (vm_act_level() || (first && vmp.act_pressed)) in |= VM_IN_ACTION;
    if (first) vmp.act_pressed = 0;
    return in;
}

static uint32_t vm_clip_bit(void)
{
    if (vmp.clip < 0) return 0;
    if (!vmp.clip_ours) return vme.step_no - vmp.clip_step >= VMJ_NO_FILE_CLIP_STEPS ? VM_IN_CLIP_DONE : 0;
    struct video *c = vmp.clip_v;
    if (c && (c->ended || c->failed)) return VM_IN_CLIP_DONE;
    if (c && !c->frames && now_ms() - vmp.clip_ms >= VMJ_CLIP_START_MS) {
        lg("vm %s: clip %d did not begin within %d ms: taken as ended", vmp.v->slug, vmp.clip, VMJ_CLIP_START_MS);
        return VM_IN_CLIP_DONE;
    }
    return 0;
}

static struct video *vm_clip_open(const char *file)
{
    if (!av.ok) av_resolve();
    if (!av.ok || !*file) return NULL;
    struct video *c = calloc(1, sizeof *c);
    if (!c) return NULL;
    snprintf(c->path, sizeof c->path, "%s/%s", moddir, file);
    pthread_mutex_init(&c->mu, NULL);
    if (pthread_create(&c->th, NULL, video_worker, c) == 0) c->started = 1;
    return c;
}

static void vm_clip_sound(int clip, int on)
{
    static void (*stop)(void *);
    vmode_t *v = vmp.v;
    if (!v || clip < 0 || clip >= VM_MAX_CLIPS || !v->clip_se[clip]) return;
    if (on) { play(v->clip_se[clip]); return; }
    if (!stop) stop = (void (*)(void *))sym("_ZN11SoundEffect4stopEv");
    if (stop) stop(v->clip_se[clip]);
}

static void vm_events(void)
{
    vmode_t *v = vmp.v;
    for (int j = 0; j < vme.nevents; j++) {
        const vm_event *ev = &vme.events[j];
        switch (ev->type) {
        case VM_EV_CLIP_START: {
            const char *f = ev->a >= 0 && ev->a < VM_MAX_CLIPS ? v->clip[ev->a] : "";
            vmp.clip = ev->a; vmp.clip_ms = now_ms(); vmp.clip_step = vme.step_no;
            vmp.clip_kill = 1;                  /* one still on the glass goes first (the render thread) */
            struct video *c = *f && !vmp.replay ? vm_clip_open(f) : NULL;
            pthread_mutex_lock(&vm_mu);
            vmp.clip_v = c; vmp.clip_ours = c != NULL; vmp.clip_kill = 0;
            pthread_mutex_unlock(&vm_mu);
            if (c) vm_clip_sound(ev->a, 1);
            lg("vm %s: step %lu clip %d %s%s", v->slug, (unsigned long)vme.step_no, (int)ev->a,
               c ? "plays full screen" : vmp.replay ? "(the replay says when it ends)" : "has no file: its card stands 2 s",
               c && v->clip_se[ev->a] ? ", its sound with it" : "");
            break;
        }
        case VM_EV_CLIP_STOP:
            lg("vm %s: step %lu clip %d %s", v->slug, (unsigned long)vme.step_no, (int)ev->a, ev->b ? "skipped" : "ended");
            if (ev->b) vm_clip_sound(ev->a, 0);             /* skipped: its sound stops with its picture */
            vmp.clip = -1; vmp.clip_ours = 0; vmp.clip_kill = 1;
            break;
        case VM_EV_PHASE_START:
            lg("vm %s: step %lu phase %d starts (try %d)", v->slug, (unsigned long)vme.step_no, (int)ev->a, (int)ev->b + 1);
            break;
        case VM_EV_PHASE_WON:
            lg("vm %s: step %lu phase %d WON, health %d", v->slug, (unsigned long)vme.step_no, (int)ev->a, (int)ev->c);
            break;
        case VM_EV_PHASE_LOST:
            lg("vm %s: step %lu phase %d LOST, %d tries left", v->slug, (unsigned long)vme.step_no, (int)ev->a, (int)ev->b);
            break;
        case VM_EV_FINISHED:
            vmp.finished = 1; vmp.outcome = ev->a ? 1 : 0;
            lg("vm %s: step %lu FINISHED %s, score %d%s", v->slug, (unsigned long)vme.step_no, ev->a ? "WON" : "LOST",
               (int)ev->b, ev->c ? ", no hit taken" : "");
            break;
        default:
            break;
        }
    }
}

static int vm_holding(void)
{
    vmode_t *v = vmp.v;
    if (vmp.held) {
        if (vm_trigger(v, "go")) {
            lg("vm %s: goes on from step %lu", v->slug, (unsigned long)vme.step_no);
            vmp.held = 0;
            vmp.t0 = now_ms() - (long)(vmp.steps * 1000ul / 60ul);    /* the held time is not owed */
            return 0;
        }
        return 1;
    }
    for (int k = 0; k < vmp.nhold; k++)
        if (vmp.hold[k] == vme.step_no) {
            vmp.hold[k] = (unsigned long)-1; vmp.held = 1;
            lg("vm %s: held at step %lu", v->slug, (unsigned long)vme.step_no);
            return 1;
        }
    return 0;
}

/* <the proof folder>/swprobe there when a play begins: every change of the third button's Switch object while a play is on, logged (finding where a
 * title keeps a switch's level) */
static void vm_swprobe(void)
{
    static unsigned char last[0x68];
    if (!vmp.probe || vmp.act_si < 0 || vmp.probe > 60) return;
    const unsigned char *o = wsw[vmp.act_si].obj;
    char b[400]; size_t k = 0;
    for (int i = 8; i < 0x68 && k < sizeof b - 24; i++)
        if (o[i] != last[i]) { k += (size_t)snprintf(b + k, sizeof b - k, " +%#x:%02x>%02x", i, last[i], o[i]); last[i] = o[i]; }
    if (k) { vmp.probe++; lg("vm swprobe %s at %ld ms:%s", wsw[vmp.act_si].name, now_ms(), b); }
}

/* the mode's own run proc (mode_tick, the game's proc thread) */
static void vm_tick(pm_t *m)
{
    if (!vmp.on || vmp.waiting || vmp.m != m) return;
    vmode_t *v = vmp.v;
    long now = now_ms();
    if (m->paused) { vmp.t0 = now - (long)(vmp.steps * 1000ul / 60ul); return; }   /* a game mode has the floor: not owed */
    if (now - vmp.last_search >= 2000) { vmp.last_search = now; if (vm_search_pause) vm_search_pause(); }
    if (vmp.total_at) {                        /* PAD-1849: its total on its last frame, then the mode ends */
        if (now - vmp.total_at < VMJ_TOTAL_MS) return;
        const char *word = vmp.total_word;
        vm_finish(word, 0);
        if (!m->end_why) m->end_why = word;
        m->want_end = word;                  /* the mode ends in its own run proc, where the game ends one */
        return;
    }
    vm_swprobe();
    if (vmp.holder_coil) {                     /* the hold kept: the game never drives the holder's coil while we play */
        int st = *(volatile int *)((char *)vmp.holder_coil + COIL_OBJ_STATE);
        if (st != vmp.coil_was && st && vmp.coil_fires++ < 8)
            lg("vm %s: the game drove %s's coil (state %d) during the play: the ball may have gone", v->slug, vmp.holder_name, st);
        vmp.coil_was = st;
    }
    if (!__atomic_load_n(&vmp.pics_ready, __ATOMIC_SEQ_CST)) {
        if (now - vmp.began < VMJ_PICS_WAIT_MS) return;
        lg("vm %s: the pictures are not all on the GPU after %d ms: the play starts with what is there", v->slug, VMJ_PICS_WAIT_MS);
        vmp.pics_ready = 1;
    }
    if (!vmp.started) { vmp.started = 1; vmp.t0 = vmp.stat_t = now; lg("vm %s: the play starts", v->slug); }
    unsigned long due = (unsigned long)(now - vmp.t0) * 60ul / 1000ul;
    int more = 1;
    for (int k = 0; k < VMJ_STEPS_PER_TICK && vmp.steps < due && more; k++) {
        uint32_t in;
        if (vm_holding()) break;
        if (vmp.replay) {
            if (vmp.steps >= vmp.nrec) { vm_finish("out of replayed buttons", 0); m->want_end = "its replay ended"; return; }
            in = vmp.rec[vmp.steps];
        } else {
            in = vm_buttons(k == 0) | vm_clip_bit();
            if ((in & 7u) != vmp.last_in && vmp.nchg++ < 64)
                lg("vm %s: step %lu buttons %s%s%s", v->slug, (unsigned long)vme.step_no, in & VM_IN_LEFT ? "L" : "-",
                   in & VM_IN_RIGHT ? "R" : "-", in & VM_IN_ACTION ? "A" : "-");
            vmp.last_in = in & 7u;
        }
        struct timespec s0, s1;
        pthread_mutex_lock(&vm_mu);
        clock_gettime(CLOCK_MONOTONIC, &s0);
        more = vm_step(&vme, in);
        clock_gettime(CLOCK_MONOTONIC, &s1);
        pthread_mutex_unlock(&vm_mu);
        {   /* the engine's step on the game's CPU (the plan's budget row) */
            double ms = (double)(s1.tv_sec - s0.tv_sec) * 1000.0 + (double)(s1.tv_nsec - s0.tv_nsec) / 1e6;
            vmp.step_ms += ms; if (ms > vmp.step_max) vmp.step_max = ms;
        }
        vmp.steps++; vmp.stat_steps++;
        if (vme.list.n > vmp.max_n) vmp.max_n = vme.list.n;
        vm_cues(vme.step_no - 1);
        vm_events();
    }
    if (vmp.steps + VMJ_STEPS_PER_TICK < due && !vmp.held) {     /* far behind (a stall): the clock is not owed */
        vmp.behind += due - vmp.steps;
        vmp.t0 = now - (long)(vmp.steps * 1000ul / 60ul);
    }
    if (now - vmp.stat_t >= 60000) {
        lg("vm %s: in the last %ld ms %lu steps (60 a second is %ld), %lu dropped by stalls so far, the largest draw "
           "list %lu entries", v->slug, now - vmp.stat_t, vmp.stat_steps, (now - vmp.stat_t) * 60 / 1000, vmp.behind, vmp.max_n);
        vmp.stat_t = now; vmp.stat_steps = 0; vmp.max_n = 0;
    }
    if (!more) {
        const char *word = vme.outcome == 1 ? "won" : "lost";
        long long pts = (long long)vme.score * v->pay_scale;
        if (pts < v->pay_floor) pts = v->pay_floor;
        if (pts > 0) { pts = mode_score(m, pts); m->total += pts; }
        vmp.paid = pts;
        lg("vm %s: pays %lld (%d x %lld%s)", v->slug, pts, (int)vme.score, v->pay_scale,
           pts == v->pay_floor && (long long)vme.score * v->pay_scale < v->pay_floor ? ", its floor" : "");
        /* PAD-1849: what the play paid in all (its start's pay too) on its last frame, then the mode ends */
        vmp.total_pts = (v->pay_start > 0 ? v->pay_start : 0) + (pts > 0 ? pts : 0);
        vmp.total_word = word;
        if (vmp.clip >= 0 && vmp.clip_ours) vm_clip_sound(vmp.clip, 0);
        vmp.clip_ours = 0; vmp.clip_kill = 1;   /* its last frame, not a clip, under the total */
        vmp.total_at = now | 1;
        lg("vm %s: the play is over (%s): its total, %lld points, stays on its last frame for %d ms", v->slug, word,
           vmp.total_pts, VMJ_TOTAL_MS);
    }
}

/* ---- drawing (al_flip_display, the render thread, mu held) -------------------------------------------------------- */
static float vm_fx(int32_t v) { return (float)v / 65536.0f; }
static ALLEGRO_COLOR vm_col(uint32_t c, float alpha)      /* straight 0xRRGGBBAA x alpha, premultiplied for Allegro */
{
    float a = (float)(c & 0xff) / 255.0f * alpha;
    ALLEGRO_COLOR k = { (float)((c >> 24) & 0xff) / 255.0f * a, (float)((c >> 16) & 0xff) / 255.0f * a,
                        (float)((c >> 8) & 0xff) / 255.0f * a, a };
    return k;
}

static void vm_draw_clip(float W, float H)
{
    struct video *c = vmp.clip_v;
    gx.fill_rect(0, 0, W, H, vm_col(0x000000ffu, 1));
    if (!c || !c->seq) return;
    if (c->seq != c->shown) {
        pthread_mutex_lock(&c->mu);
        if (c->bmp && (al.bw(c->bmp) != c->w || al.bh(c->bmp) != c->h)) { al_destroy_bitmap_(c->bmp); c->bmp = NULL; }
        if (!c->bmp) { int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP | AL_MIN_LINEAR | AL_MAG_LINEAR); c->bmp = al.create(c->w, c->h); al.set_flags(fl); }
        if (c->bmp) {
            struct { void *data; int format, pitch, pixel_size; } *lr = al.lock(c->bmp, AL_PIXEL_ABGR_8888_LE, AL_LOCK_WRITEONLY);
            if (lr) {
                for (int y = 0; y < c->h; y++) memcpy((char *)lr->data + (long)y * lr->pitch, c->front + (long)y * c->w * 4, (size_t)c->w * 4);
                al.unlock(c->bmp);
            }
        }
        c->shown = c->seq;
        pthread_mutex_unlock(&c->mu);
    }
    static const float all[4] = { 0, 0, 100, 100 };
    if (c->bmp) draw_fit(c->bmp, c->w, c->h, all, W, H);
}

/* PAD-1801: while the play waits for the ball (PAD-1785) the player is shown where to put it: a strip across the game's
 * screen (the game still showing above and below it) with the mode's title and a pulsing SHOOT THE SCOOP, in the mode's
 * title font when it names one (else Allegro's own). Drawn every frame of the wait; gone with the wait. */
/* the mode's title font as Allegro's (font_title names the game's JJPEFont, not an ALLEGRO_FONT); none: the built-in */
static void *vm_title_font(pm_t *m) { return m->font_title && jfont ? jfont(m->font_title) : NULL; }

static void vm_draw_prompt(vmode_t *v, pm_t *m)
{
    if (!v->wait_banner) {                      /* the game's screen as it is: the banner only when the mode asks */
        if (!vmp.prompt_up) { vmp.prompt_up = -1; lg("vm %s: waits for the ball with no banner (the mode did not ask for one)", v->slug); }
        return;
    }
    if (!gx_begin()) return;
    float W = gx.W, H = gx.H, y0 = H * 0.60f, bh = H * 0.30f, edge = H * 0.006f;
    long ph = (now_ms() - vmp.began) % 1000;
    unsigned a = (unsigned)(102 + 153 * (ph < 500 ? ph : 1000 - ph) / 500);   /* the words breathe once a second */
    gx.fill_rect(0, y0, W, y0 + bh, vm_col(0x000000b8u, 1));
    gx.fill_rect(0, y0, W, y0 + edge, vm_col(0xffd228ffu, 1));
    gx.fill_rect(0, y0 + bh - edge, W, y0 + bh, vm_col(0xffd228ffu, 1));
    gx_text_box(vm_title_font(m), 0xffffffffu, W * 0.04f, y0 + bh * 0.08f, W * 0.92f, bh * 0.28f, *v->title ? v->title : v->slug);
    gx_text_box(vm_title_font(m), 0xffd22800u | a, W * 0.04f, y0 + bh * 0.42f, W * 0.92f, bh * 0.44f, "SHOOT THE SCOOP");
    gx_end();
    if (!vmp.prompt_up) {
        vmp.prompt_up = 1;
        lg("vm %s: shows SHOOT THE SCOOP while it waits for the ball (on the screen, %s)", v->slug,
           m->font_title ? "in the mode's title font" : "in Allegro's own font");
    }
}

/* PAD-1849: the play's total over its last frame - a band across the middle with "TOTAL" over the points it paid, in
 * the mode's title font (else Allegro's own), the banner's colours; it fades in */
static void vm_draw_total(pm_t *m, float W, float H)
{
    long t = now_ms() - vmp.total_at;
    unsigned a = t >= VMJ_TOTAL_FADE_MS ? 255u : (unsigned)(t < 0 ? 0 : t * 255 / VMJ_TOTAL_FADE_MS);
    float y0 = H * 0.32f, bh = H * 0.36f, edge = H * 0.006f;
    char num[40]; vm_commas(vmp.total_pts, num, sizeof num);
    ALLEGRO_TRANSFORM id; gx.ident_xf(&id); gx.use_xf(&id);
    gx.set_blender(0, 1, 3);
    gx.fill_rect(0, y0, W, y0 + bh, vm_col(0x000001c7u, (float)a / 255.0f));
    gx.fill_rect(0, y0, W, y0 + edge, vm_col(0xffd228ffu, (float)a / 255.0f));
    gx.fill_rect(0, y0 + bh - edge, W, y0 + bh, vm_col(0xffd228ffu, (float)a / 255.0f));
    gx_text_box(vm_title_font(m), 0xffffff00u | a, W * 0.04f, y0 + bh * 0.08f, W * 0.92f, bh * 0.28f, "TOTAL");
    gx_text_box(vm_title_font(m), 0xffd22800u | a, W * 0.04f, y0 + bh * 0.40f, W * 0.92f, bh * 0.48f, num);
}

static void vm_frame(pm_t *m)
{
    vmode_t *v = vm_of(m);
    if (!v || !vmp.on || vmp.m != m) return;
    vm_upload(v);
    if (vmp.waiting) { vm_draw_prompt(v, m); return; }   /* PAD-1785: the pictures load while it waits; PAD-1801:
                                                            * the player is told where to put the ball */
    if (vmp.clip_kill && vmp.clip_v) {             /* a clip that ended or was replaced: off the glass, its texture freed */
        pthread_mutex_lock(&vm_mu);
        struct video *c = vmp.clip_v;
        if (vmp.clip_kill) vmp.clip_v = NULL;
        pthread_mutex_unlock(&vm_mu);
        if (c && !vmp.clip_v) video_stop(c);
    }
    if (!gx_begin()) return;
    struct timespec t0, t1; clock_gettime(CLOCK_MONOTONIC, &t0);
    float W = gx.W, H = gx.H;
    if (vmp.clip >= 0 && vmp.clip_ours && vmp.clip_v) {   /* a clip of the mode's own: nothing of ours over it */
        vm_draw_clip(W, H);
        gx_end();
        return;
    }
    pthread_mutex_lock(&vm_mu);
    if (vme.list.step != vm_drawn_step) {
        size_t n = vme.list.n < VM_MAX_ENTRIES ? vme.list.n : VM_MAX_ENTRIES;
        memcpy(&vm_front, &vme.list, offsetof(pm_vm_list, e) + n * sizeof(pm_vm_entry));
        vm_drawn_step = vme.list.step;
    }
    pthread_mutex_unlock(&vm_mu);
    const pm_vm_list *l = &vm_front;
    float sw = (float)(vme.doc.stage_w > 0 ? vme.doc.stage_w : 1360), sh = (float)(vme.doc.stage_h > 0 ? vme.doc.stage_h : 768);
    float s = W / sw < H / sh ? W / sw : H / sh, ox = (W - sw * s) / 2, oy = (H - sh * s) / 2;
    float shx = vm_fx(l->frame.shake_x), shy = vm_fx(l->frame.shake_y);
    if (l->frame.cover_game) gx.fill_rect(0, 0, W, H, vm_col(l->frame.clear | 0xffu, 1));   /* the bars too */
    ALLEGRO_TRANSFORM t; gx.ident_xf(&t); gx.scale_xf(&t, s, s); gx.trans_xf(&t, ox, oy); gx.use_xf(&t);
    int blend = -1, holding = 0;
    void *last_b = NULL; unsigned runs = 0;
    for (uint32_t i = 0; i < l->n; i++) {
        const pm_vm_entry *en = &l->e[i];
        int b = en->tag == PM_VM_QUAD ? en->u.q.blend : en->u.b.blend;
        if (b != blend) {
            if (holding && vm_hold_drawing) { vm_hold_drawing(0); holding = 0; }
            gx.set_blender(0 /*ADD*/, 1 /*ONE*/, b == PM_BLEND_ADD ? 1 /*ONE*/ : 3 /*INVERSE_ALPHA*/);
            blend = b; last_b = NULL;
        }
        if (en->tag == PM_VM_QUAD) {
            const pm_vm_quad *q = &en->u.q;
            void *bmp = NULL;
            for (int k = 0; k < v->npic; k++) if (v->pic[k].atlas == q->atlas) { bmp = v->pic[k].bmp; break; }
            if (!bmp || !vm_draw_region) continue;
            if (!holding && vm_hold_drawing) { vm_hold_drawing(1); holding = 1; }
            if (bmp != last_b) { runs++; last_b = bmp; }
            float kx = vm_fx(q->scale_x), ky = vm_fx(q->scale_y);
            if (kx == 0) kx = 0.0001f;
            if (ky == 0) ky = 0.0001f;
            float qa = (float)q->alpha / 255.0f;
            uint32_t tint = q->tint;
            vm_draw_region(bmp, (float)q->sx, (float)q->sy, (float)q->sw, (float)q->sh, vm_col(tint, qa),
                           vm_fx(q->ax) * q->sw, vm_fx(q->ay) * q->sh, vm_fx(q->x) + shx, vm_fx(q->y) + shy, kx, ky,
                           vm_fx(q->turn) * 3.14159265f / 180.0f, 0);
        } else {
            const pm_vm_box *bx = &en->u.b;
            if (holding && vm_hold_drawing) { vm_hold_drawing(0); holding = 0; }
            float x = vm_fx(bx->x) + shx, y = vm_fx(bx->y) + shy;
            gx.fill_rect(x, y, x + vm_fx(bx->w), y + vm_fx(bx->h), vm_col(bx->colour, 1));
            last_b = NULL; runs++;
        }
    }
    if (holding && vm_hold_drawing) vm_hold_drawing(0);
    if (l->frame.flash & 0xff) {
        gx.set_blender(0, 1, 3);
        gx.fill_rect(0, 0, sw, sh, vm_col(l->frame.flash, 1));
    }
    if (vmp.total_at) vm_draw_total(m, W, H);     /* PAD-1849 */
    gx_end();
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double ms = (double)(t1.tv_sec - t0.tv_sec) * 1000.0 + (double)(t1.tv_nsec - t0.tv_nsec) / 1e6;
    vmp.draws++; vmp.draw_ms += ms; if (ms > vmp.draw_max) vmp.draw_max = ms;
    if (vmp.draws == 1 || vmp.draws % 1800 == 0)
        lg("vm %s: frame %lu at step %u: %u entries, %u draw runs, %.3f ms (display %.0fx%.0f, stage x%.4f at %.0f,%.0f)",
           v->slug, vmp.draws, l->step, l->n, runs, ms, W, H, s, ox, oy);
}

/* when the play ends its textures go (the render thread: they are GL's) */
static void vm_frame_idle(void)
{
    static int had;
    if (vmp.on) { had = 1; return; }
    if (!had) return;
    had = 0;
    for (int i = 0; i < nvmodes; i++) vm_free_gpu(&vmodes[i]);
    if (vmp.clip_v) { struct video *c = vmp.clip_v; vmp.clip_v = NULL; video_stop(c); }
}

/* ---- the mode's code (API 3) ----------------------------------------------------------------------------------- */
/* 1 won, 0 lost, -1 not played to an end (yet, or ended from outside) - the last play of the mode whose callback runs */
JMAPI int jm_video_outcome(void)
{
    pm_t *m = jm("jm_video_outcome");
    return m && vm_last.m == m ? vm_last.outcome : -1;
}
JMAPI long long jm_video_score(void)       /* the video mode's own score of that play */
{
    pm_t *m = jm("jm_video_score");
    return m && vm_last.m == m ? vm_last.score : 0;
}
JMAPI long long jm_video_paid(void)        /* the pinball points it paid (score x score_scale, at least its floor) */
{
    pm_t *m = jm("jm_video_paid");
    return m && vm_last.m == m ? vm_last.paid : 0;
}
JMAPI int jm_video_playing(void)           /* 1 while its play is on the screen */
{
    pm_t *m = jm("jm_video_playing");
    return m && vm_playing(m);
}

/* ---- a held ball (PAD-1971) -----------------------------------------------------
 * hold_ball / jm_hold_ball: no ball moves while a mode's opening plays.  Every kick
 * the game asks of a ball device (the kick gates: its scoop, its trough, its auto
 * launcher, whatever kicks on the title) is kept; its launch button is the mode's,
 * not dispatched to the game; the ball search waits.  Letting go makes the kicks
 * kept, once each, in the order the game asked for them.  The mode's end, a pause
 * (a game mode has the floor), the ball's end and HOLD_MAX_S let go too. */
static const char *hb_name(void *o)
{
    for (int i = 0; i < vm_nholders; i++) if (vm_holders[i].o == o) return vm_holders[i].name;
    return "a ball device";
}
static void mb_kicks_mark(void)
{
    for (int k = 0; k < vm_nkicks; k++) vm_kicks[k].base = vm_kicks[k].n;
}
/* 3 s after a mode's multiball: the balls the game says are in play, its ball
 * saver, and the kicks it asked of its ball devices since the request.  No kick
 * asked: the game took the request and served nothing (a multiball of one ball
 * on a machine); kicks asked and no ball out: the device did not fire. */
static void mb_check(pm_t *m)
{
    char kicks[400] = ""; size_t o = 0; unsigned total = 0;
    for (int k = 0; k < vm_nkicks; k++) {
        unsigned d = vm_kicks[k].n - vm_kicks[k].base;
        if (!d) continue;
        total += d;
        if (o < sizeof kicks - 80) o += (size_t)snprintf(kicks + o, sizeof kicks - o, "%s%s %u", o ? ", " : "", hb_name(vm_kicks[k].o), d);
    }
    int t = saver_now();
    lg("\"%s\" MULTIBALL after 3 s: %d ball(s) in play (%d asked for), %d accounted for, ball saver %s (%d.%02d s left); "
       "kicks the game asked for since: %s",
       m->name, balls_in_play ? balls_in_play() : -1, m->mb_balls, balls_known ? balls_known() : -1,
       saver_running && saver_running() ? "running" : "NOT running", t / 100, t % 100, total ? kicks : vm_nkvts ? "NONE" : "not watched (no kick gates on this title)");
}
/* 1: kept; 0: the hold has let go, the kick is the game's */
static int hb_keep(void *self, int n)
{
    int k, kept = 1;
    pthread_mutex_lock(&hb_mu);
    if (!hb.on) kept = 0;
    else {
        for (k = 0; k < hb.nkept && hb.kept[k].o != self; k++) {}
        if (k == hb.nkept) {
            if (k < VMJ_HOLDERS) {
                hb.kept[k].o = self; hb.kept[k].n = n; hb.nkept++;
                lg("\"%s\": the game asked %s to kick (%d): kept while the ball is held", hb.m->name, hb_name(self), n);
            }
        } else if (n > hb.kept[k].n) hb.kept[k].n = n;
    }
    pthread_mutex_unlock(&hb_mu);
    return kept;
}
static void hold_ball(pm_t *m, int on, const char *why)
{
    if (on) {
        if (!hb_installed || !vm_nkvts) {
            lg("\"%s\": the ball is NOT held (%s): no ball device's kick can be kept on this title", m->name, why);
            return;
        }
        if (hb.on) { hb.m = m; return; }
        hb.m = m; hb.since = hb.last_search = now_ms(); hb.presses = 0; hb.nkept = 0;
        __atomic_store_n(&hb.on, 1, __ATOMIC_SEQ_CST);
        if (vm_search_pause) vm_search_pause();
        lg("\"%s\": BALL HELD (%s): every kick the game asks for is kept, %s is the mode's, the ball search waits; %d ball(s) in play",
           m->name, why, hb.act_si >= 0 ? wsw[hb.act_si].name : "no launch button", balls_in_play ? balls_in_play() : -1);
        return;
    }
    if (!hb.on || hb.m != m) return;
    pthread_mutex_lock(&hb_mu);
    __atomic_store_n(&hb.on, 0, __ATOMIC_SEQ_CST);
    int nk = hb.nkept; struct { void *o; int n; } ks[VMJ_HOLDERS];
    for (int k = 0; k < nk; k++) { ks[k].o = hb.kept[k].o; ks[k].n = hb.kept[k].n; }
    hb.nkept = 0;
    pthread_mutex_unlock(&hb_mu);
    char made[400] = ""; size_t o = 0;
    for (int k = 0; k < nk; k++) {
        vm_kick_now(ks[k].o, ks[k].n > 0 ? ks[k].n : 1);
        if (o < sizeof made - 70) o += (size_t)snprintf(made + o, sizeof made - o, "%s%s", k ? ", " : "", hb_name(ks[k].o));
    }
    lg("\"%s\": BALL GOES ON (%s) after %ld ms: %d kick(s) kept made now%s%s; the launch button pressed %u time(s) while held; %d ball(s) in play",
       m->name, why, now_ms() - hb.since, nk, o ? ": " : "", made, hb.presses, balls_in_play ? balls_in_play() : -1);
}
/* starts_tick (the game's proc thread, mu held) */
static void hb_tick(void)
{
    if (!hb.on) return;
    pm_t *m = hb.m;
    long t = now_ms();
    if (!in_game()) { hold_ball(m, 0, "the ball is over"); return; }
    if (m == &sel_pm) { if (!sel_open) { hold_ball(m, 0, "the mode list is closed"); return; } }   /* PAD-2493 */
    else if (!running(m) || m->want_end) { hold_ball(m, 0, "its end"); return; }
    if (m->paused) { hold_ball(m, 0, "a game mode has the floor"); return; }
    if (t - hb.since > HOLD_MAX_S * 1000L) { hold_ball(m, 0, "held its longest"); return; }
    if (t - hb.last_search >= 2000) { hb.last_search = t; if (vm_search_pause) vm_search_pause(); }
}

/* ---- a mode's multiball, watched (PAD-2070) ------------------------------------------------------------------------
 * From a mode's multiball (or add a ball) till the mode stops running: every kick the game asks of a ball device is
 * logged (vm_kick_gate), and a thread of our own reads the game's trough and auto launch coils and the shooter lane's
 * switch every 2 ms and logs each fire and each ball in and out of the lane, with the time.  A ball that sits in the
 * lane MBW_LANE_MS with no launch is launched by the auto plunger's own kick (the device's kick, as the game makes it):
 * nobody plunges in a mode's multiball, from the mode's start to its end, unless the file says auto_launch = no (PAD-2437).
 * Godfather 02.03: a ball locked in the lockup trough while a mode's multiball ran started the game's own Turf War
 * multiball, held off by the mode, and the game served the locked ball's replacement to the lane and waited for a
 * plunge, as after a lock in its own play: a ball that sat there till the player plunged it (machine, 1.772.0). */
#define MBW_LANE_MS  500            /* a ball settled in the lane */
#define MBW_RETRY_MS 2500           /* a launch that failed: the next try */
#define MBW_TRIES    4              /* then the log says so, and a try every MBW_SLOW_MS */
#define MBW_SLOW_MS  10000
static void *mbw_thread(void *a)
{
    (void)a;
    int was[4] = { 0 }, lane_was = 0;
    long lane_in = 0;
    for (;;) {
        if (!mbw.m) { memset(was, 0, sizeof was); lane_was = 0; mbw.lane_at = 0; usleep(20000); continue; }
        long t = now_ms();
        for (int b = 0; b < mbw.ncoils; b++) {
            int on = *(volatile int *)((char *)mbw.coils[b].o + COIL_OBJ_STATE) != 0;
            if (on && !was[b])
                lg("\"%s\" multiball: %s fired; %d ball(s) in play", mbw.name, mbw.coils[b].name, balls_in_play ? balls_in_play() : -1);
            was[b] = on;
        }
        int lane = mbw.lane && mbw.lane[62];            /* the Switch's live state (swdump.py) */
        if (lane && !lane_was) { lane_in = t; mbw.lane_at = t; lg("\"%s\" multiball: a ball in the shooter lane (%s)", mbw.name, mbw.lane_name); }
        if (!lane && lane_was) { mbw.lane_at = 0; lg("\"%s\" multiball: the ball left the shooter lane after %.1f s", mbw.name, (t - lane_in) / 1000.0); }
        lane_was = lane;
        usleep(2000);
    }
    return NULL;
}
/* the shooter lane, what launches it, and the coils worth watching */
static void mbw_find(void)
{
    static int done;
    if (done) return;
    done = 1;
    for (int i = 0; i < vm_nholders && !mbw.plunger; i++)
        if (vm_holders[i].kicker && strstr(vm_holders[i].name, "autoplunger") && *vm_holders[i].sw) {
            mbw.plunger = vm_holders[i].o;
            snprintf(mbw.plunger_name, sizeof mbw.plunger_name, "%s", vm_holders[i].name);
            snprintf(mbw.lane_name, sizeof mbw.lane_name, "%s", vm_holders[i].sw);
            mbw.lane = sym(vm_holders[i].sw);
        }
    char cl[300] = ""; size_t o = 0;
    for (int i = 0; i < vm_nholders && mbw.ncoils < 4; i++) {
        if (!vm_holders[i].kicker || !vm_holders[i].coil_o || (!strstr(vm_holders[i].name, "trough") && !strstr(vm_holders[i].name, "autoplunger"))) continue;
        int k;
        for (k = 0; k < mbw.ncoils && mbw.coils[k].o != vm_holders[i].coil_o; k++) {}
        if (k < mbw.ncoils) continue;
        mbw.coils[k].o = vm_holders[i].coil_o;
        snprintf(mbw.coils[k].name, sizeof mbw.coils[k].name, "%s", vm_holders[i].coil);
        mbw.ncoils++;
        o += (size_t)snprintf(cl + o, sizeof cl - o, "%s%s", o ? ", " : "", vm_holders[i].coil);
    }
    lg("multiball watch: shooter lane %s, launched by %s; coils watched: %s",
       mbw.lane ? mbw.lane_name : "NOT FOUND", mbw.plunger ? mbw.plunger_name : "NOTHING (no auto plunger found)", mbw.ncoils ? cl : "NONE");
}
/* mu held */
static void mbw_start(pm_t *m)
{
    if (mbw.m == m) return;
    static int th;
    mbw_find();
    if (!th) {
        pthread_t t;
        th = pthread_create(&t, NULL, mbw_thread, NULL) == 0 ? 1 : -1;
        if (th > 0) pthread_detach(t);
        else lg("multiball watch: FAIL - no watch thread");
    }
    snprintf(mbw.name, sizeof mbw.name, "%s", m->name);
    mbw.tries = mbw.fault = mbw.launches = 0; mbw.launched_at = 0;
    mbw.m = m;
}
static void mbw_stop(const char *why)
{
    if (!mbw.m) return;
    mbw.m = NULL;
    lg("\"%s\" multiball watch over (%s): %d ball(s) launched from the shooter lane by the mode", mbw.name, why, mbw.launches);
}
/* 1 = time to launch the ball that came to the lane at `at` (the first try, or the next one) */
static int lane_due(long t, long at, long launched_at, int tries)
{
    if (!at || t - at < MBW_LANE_MS) return 0;
    return !launched_at || t - launched_at >= (tries >= MBW_TRIES ? MBW_SLOW_MS : MBW_RETRY_MS);
}
/* the auto plunger's own kick; its number is the try, so a ball that will not go gets the game's harder kicks */
static void lane_launch(const char *who, long t, long at)
{
    if (mbw.tries == MBW_TRIES && !mbw.fault) {
        mbw.fault = 1;
        lg("\"%s\" multiball: FAULT - the ball is still in the shooter lane after %d launches: a try every %d s now", who, MBW_TRIES, MBW_SLOW_MS / 1000);
    }
    mbw.tries++;
    if (!mbw.fault)
        lg("\"%s\": a ball has sat in the shooter lane %.1f s and the game has not launched it: %s kicks it out (try %d); "
           "%d ball(s) in play", who, (t - at) / 1000.0, mbw.plunger_name, mbw.tries, balls_in_play ? balls_in_play() : -1);
    vm_kick_now(mbw.plunger, mbw.tries > 5 ? 5 : mbw.tries);
}
/* starts_tick (the game's proc thread, mu held) */
static void mbw_tick(void)
{
    pm_t *m = mbw.m;
    if (!m) return;
    if (!in_game()) { mbw_stop("the ball is over"); return; }
    if (!running(m)) { mbw_stop("the mode is over"); return; }
    long at = mbw.lane_at, t = now_ms();
    if (!at) { mbw.tries = 0; mbw.fault = 0; mbw.launched_at = 0; return; }
    if (!m->auto_launch || hb.on || vmp.on || bsv_waiting() || !mbw.plunger) return;      /* a held ball, a video mode's play: the lane is theirs */
    if (!lane_due(t, at, mbw.launched_at, mbw.tries)) return;
    mbw.launches++;
    lane_launch(mbw.name, t, at);
}

/* ---- the balls of an ended challenge or practice (PAD-2437) ----------------------------------------------------------
 * starts_tick (mu held), from drain_begin to the ball's end: a ball save the game starts is ended, and the ball search
 * waits, so nothing kicks a ball back up for the player to watch die.  The search waits DRAIN_QUIET_MS only: a ball
 * stuck for good must still be found.  A ball in the shooter lane stays there while others drain; the last one is
 * launched, or the game would wait for a plunge that nobody makes. */
#define DRAIN_QUIET_MS 20000
static void drain_tick(void)
{
    static long lane_at, search_at, seen;
    if (!ch_draining || !in_game()) { lane_at = 0; return; }
    long t = now_ms();
    if (seen != drain_at) { seen = drain_at; lane_at = search_at = 0; mbw.tries = mbw.fault = 0; mbw.launched_at = 0; mbw_find(); }
    if (mb_kill_saver && saver_running && saver_running()) { mb_kill_saver(); lg("the balls drain: a ball save the game started is ended"); }
    if (vm_search_pause && t - drain_at < DRAIN_QUIET_MS && t - search_at >= 2000) { search_at = t; vm_search_pause(); }
    if (!mbw.lane || !mbw.plunger) return;
    if (!mbw.lane[62]) { lane_at = 0; mbw.tries = mbw.fault = 0; mbw.launched_at = 0; return; }
    if (!lane_at) lane_at = t;
    if (hb.on || vmp.on || (balls_in_play && balls_in_play() > 1) || !lane_due(t, lane_at, mbw.launched_at, mbw.tries)) return;
    lane_launch("the balls drain, the last one is in the lane", t, lane_at);
}
