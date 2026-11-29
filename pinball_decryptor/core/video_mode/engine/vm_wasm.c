/* vm_wasm.c - the WebAssembly face of the engine (PAD-1657): one engine, a buffer the
 * host copies the pack into, and the step's output as plain memory JavaScript reads
 * (vm_engine.js). Built --target=wasm32-freestanding with no libc, so the calls a
 * compiler emits by itself are here. */
#include "vm_engine.h"
#include "vm_bot.h"
#include "vm_pays.h"
#include "vm_dots.h"

#define EXPORT(name) __attribute__((export_name(#name)))

void *memset(void *d, int c, unsigned long n) { unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, unsigned long n) { unsigned char *p = d; const unsigned char *q = s; while (n--) *p++ = *q++; return d; }
void *memmove(void *d, const void *s, unsigned long n)
{
    unsigned char *p = d; const unsigned char *q = s;
    if (p < q) while (n--) *p++ = *q++;
    else { p += n; q += n; while (n--) *--p = *--q; }
    return d;
}

#define PACK_MAX (1024 * 1024)
static vm_engine E;
static vm_bot B;
static uint8_t pack[PACK_MAX];
static int32_t words[VM_MAX_ENTRIES * 12 + 16];
/* PAD-1668: the pays (below) */
#define PAYS_MAX (VM_PAYS_HEAD + VM_PAYS_MAX * VM_PAY_WORDS)
static int32_t pays_words[PAYS_MAX], pays_out[24], pays_mult = 1, pays_len_orig[VM_MAX_PHASES], pays_len_pct = 100;
static vm_pay_table PT;
static vm_pays PY;

EXPORT(vmw_pack_buf) uint8_t *vmw_pack_buf(void) { return pack; }
EXPORT(vmw_pack_max) int32_t vmw_pack_max(void) { return PACK_MAX; }
static int32_t snap_n, snap_phase, seek_at;   /* PAD-1664's seek, below */
EXPORT(vmw_load) int32_t vmw_load(int32_t len) { pays_len_pct = 100; snap_n = 0; snap_phase = -1; seek_at = -1; return len < 0 || len > PACK_MAX ? VM_ERR_SHORT : vm_load(&E, pack, (uint32_t)len); }
EXPORT(vmw_err_at) int32_t vmw_err_at(void) { return E.err_at; }
/* PAD-1668: what the play pays into the pinball game (vm_pays.h, the machine's own calculator): the host copies the
 * pays table into vmw_pays_buf and loads it; every start begins it, every step adds its events */
EXPORT(vmw_pays_buf) int32_t *vmw_pays_buf(void) { return pays_words; }
EXPORT(vmw_pays_max) int32_t vmw_pays_max(void) { return PAYS_MAX; }
EXPORT(vmw_pays_load) int32_t vmw_pays_load(int32_t n) { return n < 0 || n > PAYS_MAX ? 0 : vm_pays_load(&PT, pays_words, (uint32_t)n); }
EXPORT(vmw_pays_mult) void vmw_pays_mult(int32_t m) { pays_mult = m < 1 ? 1 : m; }
static void pays_begin(int32_t level)
{
    if (!PT.ok) vm_pays_load(&PT, 0, 0);
    vm_pays_begin(&PY, &PT, pays_mult, level, E.doc.sps);
}
/* the operator's length, as the machine scales it: every phase's clock pct of the document's, from the next start */
EXPORT(vmw_length_pct) void vmw_length_pct(int32_t pct)
{
    if (pays_len_pct == 100) vm_pays_keep_lengths(&E, pays_len_orig);
    pays_len_pct = pct < 1 ? 1 : pct;
    vm_pays_lengths(&E, pays_len_orig, pays_len_pct);
}
EXPORT(vmw_pays_out) int32_t *vmw_pays_out(void)
{
    int32_t *o = pays_out;
    o[0] = (int32_t)(uint32_t)(uint64_t)PY.points; o[1] = (int32_t)((uint64_t)PY.points >> 32);
    o[2] = PY.add_a_balls; o[3] = PY.extra_balls; o[4] = PY.jackpots; o[5] = PY.multiplier; o[6] = (int32_t)PY.saved_set;
    o[7] = PY.outcome; o[8] = PY.finished; o[9] = PY.flawless; o[10] = PY.video_score; o[11] = PY.kills;
    o[12] = PY.pickups; o[13] = PY.best_combo; o[14] = PY.phases_won; o[15] = PY.phases_lost;
    o[16] = (int32_t)PY.won_mask; o[17] = (int32_t)PY.lost_mask; o[18] = PY.mult; o[19] = PY.level;
    return o;
}
EXPORT(vmw_pays_saved) int32_t vmw_pays_saved(int32_t i) { return i >= 0 && i < VM_PAYS_NAMES ? (int32_t)PY.saved[i] : 0; }
EXPORT(vmw_start) void vmw_start(uint32_t seed, int32_t level) { vm_start(&E, seed, level); pays_begin(level); }
EXPORT(vmw_step) int32_t vmw_step(uint32_t input) { int32_t r = vm_step(&E, input); vm_pays_step(&PY, &PT, &E); return r; }
EXPORT(vmw_words) int32_t vmw_words(void) { return (int32_t)vm_list_words(&E, words, sizeof(words) / sizeof(words[0])); }
EXPORT(vmw_words_buf) int32_t *vmw_words_buf(void) { return words; }
EXPORT(vmw_events) vm_event *vmw_events(void) { return E.events; }
EXPORT(vmw_nevents) int32_t vmw_nevents(void) { return E.nevents; }
EXPORT(vmw_cues) vm_sndcue *vmw_cues(void) { return E.cues; }
EXPORT(vmw_ncues) int32_t vmw_ncues(void) { return E.ncues; }
EXPORT(vmw_hash_lo) uint32_t vmw_hash_lo(void) { return (uint32_t)E.hash; }
EXPORT(vmw_hash_hi) uint32_t vmw_hash_hi(void) { return (uint32_t)(E.hash >> 32); }
EXPORT(vmw_state) int32_t vmw_state(void) { return E.state; }
EXPORT(vmw_outcome) int32_t vmw_outcome(void) { return E.outcome; }
EXPORT(vmw_score) int32_t vmw_score(void) { return E.score; }
EXPORT(vmw_check) int32_t vmw_check(void) { return vm_check(&E); }
/* PAD-1659, the app's player: start at any card ("Start here"), and what it shows beside the stage. None of
 * this is in the machine's object; the engine itself is untouched. */
EXPORT(vmw_start_at) int32_t vmw_start_at(uint32_t seed, int32_t level, int32_t card)
{
    int32_t keep = E.doc.start_card;
    if (!E.loaded || card < 0 || card >= E.doc.ncard) return 0;
    E.doc.start_card = card;
    vm_start(&E, seed, level);
    E.doc.start_card = keep;
    pays_begin(level);
    return 1;
}
EXPORT(vmw_card) int32_t vmw_card(void) { return E.card; }
/* the place's sound calibration (PAD-1663): its sound is heard ms after the step that cued it */
EXPORT(vmw_audio_offset) void vmw_audio_offset(int32_t ms) { vm_set_audio_offset(&E, ms); }
EXPORT(vmw_song_ms) int32_t vmw_song_ms(void) { return (int32_t)(((int64_t)E.song_steps * 1000) / (E.doc.sps ? E.doc.sps : 60)); }
EXPORT(vmw_song_steps) int32_t vmw_song_steps(void) { return E.song_steps; }
EXPORT(vmw_kind) int32_t vmw_kind(void) { return E.doc.nphase ? E.doc.phase[E.phase].kind : -1; }
EXPORT(vmw_phase) int32_t vmw_phase(void) { return E.phase; }
EXPORT(vmw_phase_t) int32_t vmw_phase_t(void) { return E.t; }
EXPORT(vmw_phase_len) int32_t vmw_phase_len(void) { return E.doc.nphase ? E.doc.phase[E.phase].length : 0; }
EXPORT(vmw_step_no) uint32_t vmw_step_no(void) { return E.step_no; }
EXPORT(vmw_dropped) uint32_t vmw_dropped(void) { return E.list.dropped; }
EXPORT(vmw_health) int32_t vmw_health(void) { return E.health; }
EXPORT(vmw_things) int32_t vmw_things(void)
{
    int32_t i, n = 0;
    for (i = 0; i < VM_MAX_THINGS; i++) n += E.th[i].alive != 0;
    return n;
}
/* every live thing's hit box as the collisions see it (vm_engine.c hitbox()): team, shape (0 box, 1 circle),
 * x, y, w, h in stage px 16.16 (a circle: x, y its centre, w its radius) */
static int32_t hits[VM_MAX_THINGS * 6];
EXPORT(vmw_hits_buf) int32_t *vmw_hits_buf(void) { return hits; }
EXPORT(vmw_hits) int32_t vmw_hits(void)
{
    int32_t i, n = 0;
    for (i = 0; i < VM_MAX_THINGS; i++) {
        const vm_thing *t = &E.th[i];
        const vm_kind *k;
        const vm_picture *p;
        vm_hitbox h;
        if (!t->alive || t->hidden) continue;
        k = &E.doc.kind[t->kind];
        p = &E.doc.pic[k->picture];
        h = k->hit.shape >= 0 ? k->hit : p->hit;
        if (h.shape < 0) {
            int32_t w = p->w * p->texel, hh = p->h * p->texel;
            h.shape = 0; h.x = -vm_fxmul(p->ax, w); h.y = -vm_fxmul(p->ay, hh); h.w = w; h.h = hh;
        }
        hits[n * 6] = t->team; hits[n * 6 + 1] = h.shape;
        hits[n * 6 + 2] = t->x + vm_fxmul(h.x, t->scale); hits[n * 6 + 3] = t->y + vm_fxmul(h.y, t->scale);
        hits[n * 6 + 4] = vm_fxmul(h.w, t->scale); hits[n * 6 + 5] = vm_fxmul(h.h, t->scale);
        n++;
    }
    return n;
}
EXPORT(vmw_bot_init) void vmw_bot_init(int32_t clip_steps) { vm_bot_init(&B, clip_steps); }
EXPORT(vmw_bot_input) uint32_t vmw_bot_input(void) { return vm_bot_input(&B, &E); }

/* PAD-1661, the app's editor: the stage is the engine's own still of a phase, and a drag rewrites the place it
 * moves in the loaded tables and takes the still again, so what the editor shows is what the engine draws. None of
 * this is in the machine's object. */
EXPORT(vmw_edit_still) int32_t vmw_edit_still(int32_t phase, int32_t flags) { return vm_edit_still(&E, phase, flags); }
EXPORT(vmw_place_count) int32_t vmw_place_count(void) { return E.doc.nplace; }
/* place i (over every phase, in order): x, y, scale, turn in 16.16, depth (VM's NONE keeps the thing's), hidden */
EXPORT(vmw_place_set) int32_t vmw_place_set(int32_t i, int32_t x, int32_t y, int32_t scale, int32_t turn, int32_t depth, int32_t hidden)
{
    vm_place *p;
    if (i < 0 || i >= E.doc.nplace || scale <= 0) return 0;
    p = &E.doc.place[i];
    snap_n = 0; seek_at = -1;            /* PAD-1664: a place moved changes the play from its first step */
    p->x = x; p->y = y; p->scale = scale; p->turn = turn; p->depth = depth; p->hidden = hidden ? 1 : 0;
    return 1;
}
/* PAD-1666: HUD part i's place and size (stage px 16.16), rewritten live while the editor drags it */
EXPORT(vmw_hud_set) int32_t vmw_hud_set(int32_t i, int32_t x, int32_t y, int32_t w, int32_t h)
{
    if (i < 0 || i >= E.doc.nhud || w < 0 || h < 0) return 0;
    E.doc.hud[i].x = x; E.doc.hud[i].y = y; E.doc.hud[i].w = w; E.doc.hud[i].h = h;
    return 1;
}
EXPORT(vmw_edit_burst) int32_t vmw_edit_burst(int32_t em, int32_t x, int32_t y, int32_t steps)
{
    return vm_edit_burst(&E, em, x, y, steps, 0);
}
EXPORT(vmw_emit_count) int32_t vmw_emit_count(void) { return E.doc.nemit; }
/* after vmw_edit_still with flags & 2: each HUD part as drawn, drawn, x0, y0, x1, y1 (stage px 16.16), 5 words */
EXPORT(vmw_hud_boxes_buf) int32_t *vmw_hud_boxes_buf(void) { return &E.hud_box[0][0]; }
EXPORT(vmw_hud_count) int32_t vmw_hud_count(void) { return E.doc.nhud; }
/* after vmw_edit_still: each placed thing of the phase as drawn (place j is live thing j, the phase's places spawn
 * first, in order): alive, hidden, x, y (its anchor), turn, then the frame's corners about the anchor x0, y0, x1, y1
 * (scaled, unturned), stage px 16.16; 9 words a place */
static int32_t boxes[VM_MAX_THINGS * 9];
EXPORT(vmw_place_boxes_buf) int32_t *vmw_place_boxes_buf(void) { return boxes; }
EXPORT(vmw_place_boxes) int32_t vmw_place_boxes(void)
{
    int32_t i, n;
    const vm_phase *ph;
    if (!E.loaded || E.phase < 0 || E.phase >= E.doc.nphase) return 0;
    ph = &E.doc.phase[E.phase];
    n = ph->nplace < VM_MAX_THINGS ? ph->nplace : VM_MAX_THINGS;
    for (i = 0; i < n; i++) {
        int32_t slot = E.place_th[i];      /* PAD-1664: after a seek, place i is wherever it was put, if still alive */
        const vm_thing *t = slot >= 0 ? &E.th[slot] : 0;
        int32_t *o = &boxes[i * 9];
        if (!t || !t->alive || t->place != i) { o[0] = 0; continue; }
        {
            const vm_picture *p = &E.doc.pic[E.doc.kind[t->kind].picture];
            int32_t w = vm_fxmul(p->w * p->texel, t->scale), h = vm_fxmul(p->h * p->texel, t->scale);
            int32_t x0 = -vm_fxmul(p->ax, w), y0 = -vm_fxmul(p->ay, h);
            o[0] = 1; o[1] = t->hidden; o[2] = t->x; o[3] = t->y; o[4] = t->turn;
            o[5] = x0; o[6] = y0; o[7] = x0 + w; o[8] = y0 + h;
        }
    }
    return n;
}

/* PAD-1664, the editor's timeline: scrubbing is replaying (vm_edit_seek_*), made instant by a snapshot of the play
 * state every second of the phase, so a seek restores the nearest one at or before it and plays at most 59 steps.
 * A change to the loaded tables throws away the snapshots it could have changed. None of this is in the machine. */
#define SNAP_EVERY 60
#define SNAP_MAX   121                     /* two minutes of a phase; past that a seek plays on from the last */
static uint8_t snaps[SNAP_MAX][VM_STATE_BYTES];
static int32_t snap_flags;
static void snap_save(int32_t k) { memcpy(snaps[k], VM_STATE_FIRST(&E), VM_STATE_BYTES); }
static void snap_load(int32_t k) { memcpy(VM_STATE_FIRST(&E), snaps[k], VM_STATE_BYTES); }
/* every snapshot from play step `from` on may be wrong now (0: all of them) */
EXPORT(vmw_seek_dirty) void vmw_seek_dirty(int32_t from)
{
    int32_t keep = from <= 0 ? 0 : (from + SNAP_EVERY - 1) / SNAP_EVERY;
    if (keep < snap_n) snap_n = keep;
    seek_at = -1;
}
/* the phase `phase` at play step `step` with nothing pressed, its draw list built; flags: VM_SEEK_ENDLESS. Returns
 * the step reached (the step asked), or -1 */
EXPORT(vmw_seek) int32_t vmw_seek(int32_t phase, int32_t step, int32_t flags)
{
    int32_t k, at;
    if (!E.loaded || phase < 0 || phase >= E.doc.nphase || step < 0) return -1;
    if (phase != snap_phase || flags != snap_flags) { snap_n = 0; snap_phase = phase; snap_flags = flags; }
    if (!snap_n) {
        if (!vm_edit_seek_begin(&E, phase, flags)) return -1;
        snap_save(0); snap_n = 1;
    }
    k = step / SNAP_EVERY;
    if (k > snap_n - 1) k = snap_n - 1;
    snap_load(k);
    at = k * SNAP_EVERY;
    while (at < step) {
        vm_edit_seek_step(&E);
        at++;
        if (at % SNAP_EVERY == 0 && at / SNAP_EVERY == snap_n && snap_n < SNAP_MAX) snap_save(snap_n++);
    }
    vm_edit_seek_draw(&E);
    seek_at = step;
    return step;
}
EXPORT(vmw_seek_snaps) int32_t vmw_seek_snaps(void) { return snap_n; }
/* this step's sound cues and events as the seek left them (the step just played) */
EXPORT(vmw_key_count) int32_t vmw_key_count(void) { return E.doc.nkey; }
/* key i (over every track in order): its values, in 16.16 (a tint: 0xRRGGBBAA); the caller says which snapshots
 * that changed (vmw_seek_dirty) */
EXPORT(vmw_key_set) int32_t vmw_key_set(int32_t i, int32_t a, int32_t b, int32_t ox, int32_t oy, int32_t ix, int32_t iy)
{
    vm_key *k;
    if (i < 0 || i >= E.doc.nkey) return 0;
    k = &E.doc.key[i];
    k->a = a; k->b = b; k->ox = ox; k->oy = oy; k->ix = ix; k->iy = iy;
    return 1;
}
/* key i's time (steps into the play): kept a step clear of its track's neighbours, so the keys stay in order */
EXPORT(vmw_key_at) int32_t vmw_key_at(int32_t i, int32_t at)
{
    int32_t t;
    if (i < 0 || i >= E.doc.nkey || at < 0) return 0;
    for (t = 0; t < E.doc.ntrack; t++) {
        const vm_track *tr = &E.doc.track[t];
        if (i < tr->key0 || i >= tr->key0 + tr->nkey) continue;
        if (i > tr->key0 && at <= E.doc.key[i - 1].at) return 0;
        if (i < tr->key0 + tr->nkey - 1 && at >= E.doc.key[i + 1].at) return 0;
        E.doc.key[i].at = at;
        return 1;
    }
    return 0;
}
/* a key put into track t (over every track in order) at its place `pos`, while a drag that makes it is live: the
 * tables shift as the compiler would lay them out with it. The page's own copy of the document gets the same key, and
 * the pack the commit brings back replaces all of it. */
EXPORT(vmw_key_insert) int32_t vmw_key_insert(int32_t t, int32_t pos, int32_t at, int32_t a, int32_t b, int32_t ease)
{
    vm_track *tr;
    int32_t i, at_i;
    if (t < 0 || t >= E.doc.ntrack || E.doc.nkey >= VM_MAX_KEYS) return 0;
    tr = &E.doc.track[t];
    if (pos < 0 || pos > tr->nkey) return 0;
    if ((pos > 0 && at <= E.doc.key[tr->key0 + pos - 1].at) || (pos < tr->nkey && at >= E.doc.key[tr->key0 + pos].at)) return 0;
    at_i = tr->key0 + pos;
    for (i = E.doc.nkey; i > at_i; i--) E.doc.key[i] = E.doc.key[i - 1];
    E.doc.nkey++;
    memset(&E.doc.key[at_i], 0, sizeof(vm_key));
    E.doc.key[at_i].at = at; E.doc.key[at_i].a = a; E.doc.key[at_i].b = b;
    E.doc.key[at_i].ease = ease; E.doc.key[at_i].curve = -1;
    tr->nkey++;
    for (i = 0; i < E.doc.ntrack; i++) if (i != t && E.doc.track[i].key0 >= at_i) E.doc.track[i].key0++;
    return 1;
}

/* ---- PAD-1676: the dots preview, the same renderer as the dot-matrix machines' ----------------------------------
 * The host copies each picture's 1/8 copy (core/video_mode/dots.py, premultiplied RGBA) into vmw_dots_mem at an
 * offset of its choosing and names it with vmw_dots_pic; vmw_dots draws the current list into 128 x 32 RGB dots. */
#define DOTS_MEM (4 * 1024 * 1024)            /* the dots budget's pictures in memory (budgets.py) */
static uint8_t dots_mem[DOTS_MEM];
static vm_dots_pic dots_pics[VMD_MAX_PICS];
static uint8_t dots_out[VMD_W * VMD_H * 3];
EXPORT(vmw_dots_mem) uint8_t *vmw_dots_mem(void) { return dots_mem; }
EXPORT(vmw_dots_mem_max) int32_t vmw_dots_mem_max(void) { return DOTS_MEM; }
EXPORT(vmw_dots_clear) void vmw_dots_clear(void) { memset(dots_pics, 0, sizeof dots_pics); }
EXPORT(vmw_dots_pic) int32_t vmw_dots_pic(int32_t atlas, int32_t off, int32_t w, int32_t h)
{
    if (atlas < 0 || atlas >= VMD_MAX_PICS || off < 0 || w <= 0 || h <= 0 || (int64_t)off + (int64_t)w * h * 4 > DOTS_MEM)
        return 0;
    dots_pics[atlas].px = dots_mem + off; dots_pics[atlas].w = w; dots_pics[atlas].h = h;
    return 1;
}
static vm_dots_cfg dots_cfg;
/* the panel: the stage's band, colour or mono; then each phase's own band (vmw_dots_phase_band, -1 none) */
EXPORT(vmw_dots_panel) void vmw_dots_panel(int32_t band_top, int32_t panel, uint32_t mono_rgb)
{
    vm_dots_cfg_init(&dots_cfg, band_top, panel, mono_rgb);
}
EXPORT(vmw_dots_phase_band) void vmw_dots_phase_band(int32_t phase, int32_t top)
{
    if (phase >= 0 && phase < VM_MAX_PHASES) dots_cfg.band_phase[phase] = (int16_t)top;
}
EXPORT(vmw_dots_band) int32_t vmw_dots_band(void) { return vm_dots_band(&E, &dots_cfg); }
EXPORT(vmw_dots) uint8_t *vmw_dots(void)
{
    vm_dots_render(&E, dots_pics, VMD_MAX_PICS, &dots_cfg, dots_out);
    return dots_out;
}
