/* vm_runtime.h - a video mode on the machine (PAD-1660): the video mode engine played inside a real game.
 *
 * The app's Write and Try it turn a video mode (modes/<folder>/video_mode.json) into a code mode of its own
 * (plugins/stern/video_mode_build.py): <folder>.c, written by the build, is no more than
 *
 *     #define VM_FOLDER "<folder>"
 *     #include "machine/vm_data.h"      the compiled pack, its seed, the machine name of each sound and clip
 *     #include "machine/vm_engine.c"    the engine itself, the same C the app's player is built from
 *     #include "machine/vm_sound.h"     its sound cues through the mode's own sound route (PAD-1667)
 *     #include "vm_runtime.h"           this file: everything else
 *
 * and beside mode.so on the card go <folder>.padgfx (its pictures and font sheets, each named "a<atlas>" as the
 * engine names them) and <folder>.assets (its sounds and clips, as any code mode's).
 *
 * What a play is, start to finish:
 *   start      Start mode now (/dump/<folder>.start), or the game asking for it (PAD-1668 adds the entries): in a game
 *              only; pm_begin, then pm_screen_game(1): the ball is held where it waits (the shooter lane, the scoop),
 *              the flippers are dead, the four buttons are the mode's (read as levels, pm_input), the ball search
 *              waits. The picture set loads (the engine waits for it, at most PICS_WAIT_MS); the game's music fades
 *              and the mode's own begins quiet.
 *   each tick  the engine steps 60 times a second of the game's clock (at most STEPS_PER_TICK a tick), each step's
 *              buttons the flipper buttons and Action as held (a tap inside a step reads held for that step); its
 *              sound cues go out (vm_sound.h); a clip card plays the mode's clip full screen and tells the engine when
 *              it ended; the newest draw list is handed over (pm_gfx_*), drawn on the game's next frame at the
 *              machine's own frame rate, the game's display covered while the list says so.
 *   the end    the engine's flow ends (won or lost, after its won or lost clip): the mode's music fades, the game's
 *              comes back, the list comes off the glass, pm_screen_game(0) gives the ball back (the game kicks it
 *              out of the scoop, Action or the plunger launches it from the lane) and the flippers, and pm_end.
 *   from outside  a tilt or slam, the game's end, the ball's end, the service menu (Service Select in a game opens
 *              it while the game goes on: pm_service_presses), the 5 minute cap, a mode of
 *              the game taking the screen game back: every one of these ends the play with the same clean-up.
 *
 * The log (/dump/mode.log) says each part; the end line is the native runner's own (vmrun):
 *     vm <folder>: END steps=N hash=H outcome=O score=S (why)
 * so a run on the machine is compared with the desk's step for step.
 *
 * For the emulator proof (PAD-1660) only, read at the start and never present on a machine:
 *   /dump/<folder>.replay   "seed S level L offset O": the play takes its buttons, the clip-ended bit too, from
 *                           /dump/<folder>.inputs (one byte a step, the app player's recording) instead of the
 *                           cabinet, so its draw lists are the app's for the same recording;
 *   /dump/<folder>.holds    step numbers: the engine stops BEFORE stepping past each (its list stays on the glass,
 *                           "vm <folder>: held at step N" in the log) until /dump/<folder>.go appears.
 *
 * Nothing here allocates or blocks; everything is static (the mode rules). */
#ifndef VM_RUNTIME_H
#define VM_RUNTIME_H

#include "pad_mode.h"

#ifndef VM_FOLDER
#error "define VM_FOLDER (the mode's folder name) before including vm_runtime.h"
#endif
#ifndef VM_TITLE
#define VM_TITLE VM_FOLDER
#endif

#define VMR_ATLAS_MAX   1100     /* picture atlases from 0, font atlases from 1000 (compiler.FONT_ATLAS_BASE) */
#define VMR_STEPS_PER_TICK 4
#define VMR_PICS_WAIT_MS 3000
#define VMR_CLIP_START_MS 3000   /* a clip that has not begun this long after it was asked for is taken as ended */
#define VMR_NO_FILE_CLIP_STEPS 120   /* a clip with no file stands as the engine's card this long (as the app's player) */
#define VMR_REPLAY_CAP  65536
#define VMR_HOLDS_MAX   32

static vm_engine vmr_e;
static struct pa_assets vmr_own = { .folder = VM_FOLDER };
static struct vm_sound vmr_snd = { &vmr_own, VM_SOUND_NAMES, VM_NSOUNDS, 0, 0, 0, 0 };
static int vmr_pack_ok, vmr_on, vmr_set, vmr_handle[VMR_ATLAS_MAX];
static int vmr_pics_ready, vmr_sg_bits, vmr_finished;
static unsigned long vmr_t0, vmr_steps, vmr_last_check, vmr_began, vmr_stat_t, vmr_stat_steps, vmr_stat_max_n;
static unsigned long vmr_behind, vmr_max_n_all;   /* PAD-1669: the play's largest list, for its summary */
/* the clip the engine asked for */
static int vmr_clip = -1, vmr_clip_seen, vmr_clip_ours;
static unsigned long vmr_clip_ms, vmr_clip_step;
/* the proof's replay and holds */
static unsigned char vmr_rec[VMR_REPLAY_CAP];
static unsigned long vmr_nrec, vmr_hold[VMR_HOLDS_MAX];
static int vmr_replay, vmr_nhold, vmr_held;
static uint32_t vmr_last_in;
static unsigned vmr_svc0;
static unsigned vmr_nchg;

static float vmr_fx(int32_t v) { return (float)v / 65536.0f; }
static unsigned vmr_rgb(uint32_t c) { return PM_RGB((c >> 24) & 0xff, (c >> 16) & 0xff, (c >> 8) & 0xff); }
/* A tint or a box's colour: the SDK reads 0 as "no tint" (white), so black goes as the nearest colour that is not 0
 * (1/255 of blue: no eye sees it). The words' outline glyphs are tinted black; drawn white, the HUD's words had a halo. */
static unsigned vmr_colour(uint32_t c) { unsigned v = vmr_rgb(c); return v ? v : PM_RGB(0, 0, 1); }

static void vmr_say_end(const char *why)
{
    pm_log("vm %s: END steps=%lu hash=%08lx%08lx outcome=%d score=%ld (%s)", VM_FOLDER, (unsigned long)vmr_e.step_no,
           (unsigned long)(vmr_e.hash >> 32), (unsigned long)(vmr_e.hash & 0xffffffffu), (int)vmr_e.outcome,
           (long)vmr_e.score, why);
}

/* The draw list on the glass: the engine's fixed point to the backend's floats at the last moment, shake as an
 * offset on every entry, flash as a last full-stage box (the app's player, vmodes_play.js, does the same). */
static void vmr_draw(int blank)
{
    const pm_vm_list *l = &vmr_e.list;
    float sx = vmr_fx(l->frame.shake_x), sy = vmr_fx(l->frame.shake_y);
    unsigned i;
    if (!pm_gfx_begin()) return;
    if (blank) {                          /* a clip of the mode's own is on the glass: nothing of ours over it */
        pm_gfx_cover(0, 0);
        pm_gfx_end();
        return;
    }
    pm_gfx_cover(l->frame.cover_game ? 1 : 0, vmr_rgb(l->frame.clear));
    if (l->frame.cover_game)
        pm_gfx_box(0, 0, (float)vmr_e.doc.stage_w, (float)vmr_e.doc.stage_h, vmr_colour(l->frame.clear), 1, -1);
    for (i = 0; i < l->n; i++) {
        const pm_vm_entry *en = &l->e[i];
        if (en->tag == PM_VM_QUAD) {
            const pm_vm_quad *q = &en->u.q;
            struct pm_quad d = { 0 };
            if (q->atlas >= VMR_ATLAS_MAX || !vmr_handle[q->atlas]) continue;
            d.pic = vmr_handle[q->atlas];
            d.sx = q->sx; d.sy = q->sy; d.sw = q->sw; d.sh = q->sh;
            d.x = vmr_fx(q->x) + sx; d.y = vmr_fx(q->y) + sy;
            d.ax = vmr_fx(q->ax); d.ay = vmr_fx(q->ay);
            d.scale_x = vmr_fx(q->scale_x); d.scale_y = vmr_fx(q->scale_y);
            if (d.scale_x == 0) d.scale_x = 0.0001f;
            if (d.scale_y == 0) d.scale_y = 0.0001f;
            d.turn = vmr_fx(q->turn);
            d.alpha = (float)q->alpha / 255.0f * (float)(q->tint & 0xff) / 255.0f;
            d.tint = (q->tint | 0xffu) == 0xffffffffu ? 0 : vmr_colour(q->tint);
            d.depth = (float)i;           /* the list is already in draw order */
            d.blend = q->blend == PM_BLEND_ADD ? PM_GFX_ADD : PM_GFX_NORMAL;
            pm_gfx_quad(&d);
        } else {
            /* a box is a quad of no picture (what pm_gfx_box makes), here with its blend: pm_gfx_box has none, and
             * an added box (a boss's weak-point glow) drawn over was a dull square (PAD-1669's match check) */
            const pm_vm_box *b = &en->u.b;
            struct pm_quad d = { 0 };
            d.sw = vmr_fx(b->w); d.sh = vmr_fx(b->h);
            d.x = vmr_fx(b->x) + sx; d.y = vmr_fx(b->y) + sy;
            d.alpha = (float)(b->colour & 0xff) / 255.0f;
            d.tint = vmr_colour(b->colour);
            d.depth = (float)i;
            d.blend = b->blend == PM_BLEND_ADD ? PM_GFX_ADD : PM_GFX_NORMAL;
            pm_gfx_quad(&d);
        }
    }
    if (l->frame.flash & 0xff)
        pm_gfx_box(0, 0, (float)vmr_e.doc.stage_w, (float)vmr_e.doc.stage_h, vmr_colour(l->frame.flash),
                   (float)(l->frame.flash & 0xff) / 255.0f, (float)l->n + 1);
    pm_gfx_end();
    if (l->n > vmr_stat_max_n) vmr_stat_max_n = l->n;
    if (l->n > vmr_max_n_all) vmr_max_n_all = l->n;
}

/* Every way a play ends comes here: nothing of it stays behind. */
static void vmr_finish(const char *why)
{
    unsigned back;
    if (!vmr_on) return;
    vmr_on = 0;
    vmr_say_end(why);
    /* PAD-1669: what the play cost, for the editor's budget meter (the minute lines miss a play under a minute) */
    pm_log("vm %s: the play: %lu steps, %lu dropped by stalls, the largest draw list %lu entries", VM_FOLDER,
           vmr_steps, vmr_behind, vmr_max_n_all);
    vm_sound_end(&vmr_snd);
    if (vmr_clip_ours && pm_clip_playing()) pm_clip_stop();
    vmr_clip = -1; vmr_clip_ours = 0;
    pm_gfx_clear();
    pm_gfx_cover(0, 0);
    if (vmr_set) { pm_gfx_free(vmr_set); vmr_set = 0; }
    back = pm_screen_game_on() ? pm_screen_game(0) : 0;
    if (pm_running()) pm_end();
    pm_log("vm %s: ended - %s; the game has its ball, flippers and buttons back (bits 0x%x given back) after %lu ms",
           VM_FOLDER, why, back, pm_ms() - vmr_began);
}

static void vmr_read_replay(void)
{
    char line[96];
    long n;
    vmr_replay = 0; vmr_nrec = 0; vmr_nhold = 0; vmr_held = 0;
    if (pm_read_file("/dump/" VM_FOLDER ".replay", line, sizeof line) <= 0) return;
    n = pm_read_file("/dump/" VM_FOLDER ".inputs", (char *)vmr_rec, sizeof vmr_rec);
    if (n <= 0) { pm_log("vm %s: a replay was asked for but /dump/%s.inputs is not there", VM_FOLDER, VM_FOLDER); return; }
    vmr_nrec = (unsigned long)n;
    vmr_replay = 1;
    {
        char holds[512];
        long hn = pm_read_file("/dump/" VM_FOLDER ".holds", holds, sizeof holds - 1);
        if (hn > 0) {
            unsigned long v = 0;
            int any = 0;
            long k;
            holds[hn] = 0;
            for (k = 0; k <= hn; k++) {
                char c = holds[k];
                if (c >= '0' && c <= '9') { v = v * 10 + (unsigned long)(c - '0'); any = 1; }
                else { if (any && vmr_nhold < VMR_HOLDS_MAX) vmr_hold[vmr_nhold++] = v; v = 0; any = 0; }
            }
        }
    }
}

static long vmr_word_after(const char *line, const char *key, long fallback)
{
    const char *p = line;
    while (*p) {
        const char *a = p, *b = key;
        while (*b && *a == *b) { a++; b++; }
        if (!*b && *a == ' ') {
            long v = 0, sign = 1;
            a++;
            if (*a == '-') { sign = -1; a++; }
            if (*a < '0' || *a > '9') return fallback;
            while (*a >= '0' && *a <= '9') v = v * 10 + (*a++ - '0');
            return v * sign;
        }
        p++;
    }
    return fallback;
}

static void vmr_begin(const char *why)
{
    char line[96];
    long seed = VM_SEED, level = 0, offset = -1;
    int i, missing = 0;
    char name[8];
    if (vmr_on) return;
    if (!vmr_pack_ok) { pm_log("vm %s: not started (%s): its pack did not load at boot", VM_FOLDER, why); return; }
    if (!pm_in_game()) { pm_log("vm %s: not started (%s): only in a game", VM_FOLDER, why); return; }
    if (!pm_begin()) { pm_log("vm %s: not started (%s): another mode of ours is running", VM_FOLDER, why); return; }
    pm_running_name(VM_TITLE);
    vmr_read_replay();
    if (vmr_replay) {
        long n = pm_read_file("/dump/" VM_FOLDER ".replay", line, sizeof line - 1);
        if (n > 0) {
            line[n] = 0;
            seed = vmr_word_after(line, "seed", seed);
            level = vmr_word_after(line, "level", level);
            offset = vmr_word_after(line, "offset", -1);
        }
    }
    vmr_svc0 = pm_service_presses();
    vmr_sg_bits = (int)pm_screen_game(1);
    if (!vmr_sg_bits) pm_log("vm %s: the game would not wait (no screen game): it plays on under the mode", VM_FOLDER);
    vmr_set = pm_gfx_load(VM_FOLDER ".padgfx");
    for (i = 0; i < VMR_ATLAS_MAX; i++) vmr_handle[i] = 0;
    if (vmr_set) {
        for (i = 0; i < vmr_e.doc.npic; i++) {
            int a = vmr_e.doc.pic[i].atlas;
            if (a < 0 || a >= VMR_ATLAS_MAX || vmr_handle[a]) continue;
            pm_snprintf(name, sizeof name, "a%d", a);
            vmr_handle[a] = pm_gfx_picture(vmr_set, name);
            if (!vmr_handle[a]) missing++;
        }
        for (i = 0; i < vmr_e.doc.nfont; i++) {
            int a = vmr_e.doc.font[i].atlas;
            if (a < 0 || a >= VMR_ATLAS_MAX || vmr_handle[a]) continue;
            pm_snprintf(name, sizeof name, "a%d", a);
            vmr_handle[a] = pm_gfx_picture(vmr_set, name);
            if (!vmr_handle[a]) missing++;
        }
    } else {
        pm_log("vm %s: its pictures (%s.padgfx) did not load: it plays with what it can draw", VM_FOLDER, VM_FOLDER);
    }
    pm_gfx_stage((unsigned)vmr_e.doc.stage_w, (unsigned)vmr_e.doc.stage_h);
    if (offset >= 0) vm_set_audio_offset(&vmr_e, (int32_t)offset);
    else vm_sound_calibrate(&vmr_e);
    vm_start(&vmr_e, (uint32_t)seed, (int32_t)level);
    vm_sound_start(&vmr_snd);
    vmr_on = 1; vmr_finished = 0; vmr_pics_ready = 0;
    vmr_steps = 0; vmr_behind = 0; vmr_max_n_all = 0;
    vmr_clip = -1; vmr_clip_ours = 0; vmr_last_in = 0; vmr_nchg = 0;
    vmr_began = vmr_t0 = vmr_stat_t = pm_ms();
    vmr_stat_steps = 0; vmr_stat_max_n = 0;
    pm_log("vm %s: begins (%s) - %s, seed %ld level %ld, %d phase(s), %d picture(s), %d font(s), %s; "
           "screen game bits 0x%x; %s", VM_FOLDER, why, VM_TITLE, seed, level, (int)vmr_e.doc.nphase, (int)vmr_e.doc.npic,
           (int)vmr_e.doc.nfont, vmr_set ? (missing ? "SOME MISSING from the set" : "every one in the set") : "NO picture set",
           vmr_sg_bits,
           vmr_replay ? "buttons from the replay" : "the cabinet's buttons");
    if (vmr_replay) pm_log("vm %s: replay of %lu steps, %d hold(s)", VM_FOLDER, vmr_nrec, vmr_nhold);
}

/* The cabinet's buttons for one step (the first step of a tick also counts a tap that came and went inside it). */
static uint32_t vmr_buttons(int first)
{
    const struct pm_input *in = pm_input();
    uint32_t v = 0;
    if (in->b[PM_BTN_LEFT].down || (first && in->b[PM_BTN_LEFT].pressed)) v |= VM_IN_LEFT;
    if (in->b[PM_BTN_RIGHT].down || (first && in->b[PM_BTN_RIGHT].pressed)) v |= VM_IN_RIGHT;
    if (in->b[PM_BTN_ACTION].down || (first && in->b[PM_BTN_ACTION].pressed)) v |= VM_IN_ACTION;
    return v;
}

/* The clip the engine is waiting on: has it ended? (live play: the machine's clip; no file: the card's time) */
static uint32_t vmr_clip_bit(void)
{
    if (vmr_clip < 0) return 0;
    if (!vmr_clip_ours) return vmr_e.step_no - vmr_clip_step >= VMR_NO_FILE_CLIP_STEPS ? VM_IN_CLIP_DONE : 0;
    if (pm_clip_playing()) { vmr_clip_seen = 1; return 0; }
    if (vmr_clip_seen) return VM_IN_CLIP_DONE;
    if (pm_ms() - vmr_clip_ms >= VMR_CLIP_START_MS) {
        pm_log("vm %s: clip %d did not begin within %u ms: taken as ended", VM_FOLDER, vmr_clip, VMR_CLIP_START_MS);
        return VM_IN_CLIP_DONE;
    }
    return 0;
}

static void vmr_events(void)
{
    int j;
    for (j = 0; j < vmr_e.nevents; j++) {
        const vm_event *ev = &vmr_e.events[j];
        switch (ev->type) {
        case VM_EV_CLIP_START: {
            const char *cue = ev->a >= 0 && ev->a < VM_NCLIPS ? VM_CLIP_CUES[ev->a] : "";
            vmr_clip = ev->a; vmr_clip_seen = 0; vmr_clip_ms = pm_ms(); vmr_clip_step = vmr_e.step_no;
            vmr_clip_ours = cue[0] ? pa_clip_full(&vmr_own, cue) : 0;
            pm_log("vm %s: step %lu clip %d %s", VM_FOLDER, (unsigned long)vmr_e.step_no, (int)ev->a,
                   vmr_clip_ours ? "plays full screen" : "has no file on this card: its card stands 2 s");
            break;
        }
        case VM_EV_CLIP_STOP:
            if (vmr_clip_ours && pm_clip_playing()) pm_clip_stop();
            pm_log("vm %s: step %lu clip %d %s", VM_FOLDER, (unsigned long)vmr_e.step_no, (int)ev->a,
                   ev->b ? "skipped" : "ended");
            vmr_clip = -1; vmr_clip_ours = 0;
            break;
        case VM_EV_PHASE_START:
            pm_log("vm %s: step %lu phase %d starts (try %d)", VM_FOLDER, (unsigned long)vmr_e.step_no, (int)ev->a,
                   (int)ev->b + 1);
            break;
        case VM_EV_PHASE_WON:
            pm_log("vm %s: step %lu phase %d WON, health %d", VM_FOLDER, (unsigned long)vmr_e.step_no, (int)ev->a, (int)ev->c);
            break;
        case VM_EV_PHASE_LOST:
            pm_log("vm %s: step %lu phase %d LOST, %d tries left", VM_FOLDER, (unsigned long)vmr_e.step_no, (int)ev->a,
                   (int)ev->b);
            break;
        case VM_EV_FINISHED:
            vmr_finished = 1;
            pm_log("vm %s: step %lu FINISHED %s, score %d%s", VM_FOLDER, (unsigned long)vmr_e.step_no,
                   ev->a ? "WON" : "LOST", (int)ev->b, ev->c ? ", no hit taken" : "");
            break;
        default:
            break;
        }
    }
}

static int vmr_holding(void)
{
    int k;
    if (vmr_held) {
        if (pm_trigger(VM_FOLDER ".go")) {
            pm_log("vm %s: goes on from step %lu", VM_FOLDER, (unsigned long)vmr_e.step_no);
            vmr_held = 0;
            vmr_t0 = pm_ms() - vmr_steps * 1000ul / 60ul;   /* the held time is not owed */
            return 0;
        }
        return 1;
    }
    for (k = 0; k < vmr_nhold; k++)
        if (vmr_hold[k] == vmr_e.step_no) {
            vmr_hold[k] = (unsigned long)-1;
            vmr_held = 1;
            pm_log("vm %s: held at step %lu (%lu ms)", VM_FOLDER, (unsigned long)vmr_e.step_no, pm_ms());
            return 1;
        }
    return 0;
}

static void vmr_tick(void)
{
    unsigned long now = pm_ms(), due;
    int k, more = 1;
    pa_tick(&vmr_own);
    if (now - vmr_last_check >= 250) {
        vmr_last_check = now;
        if (!vmr_on && pm_trigger(VM_FOLDER ".start")) vmr_begin("Start mode now");
        if (vmr_on && pm_trigger(VM_FOLDER ".stop")) { vmr_finish("stopped by its stop file"); return; }
    }
    if (!vmr_on) return;
    /* ended from outside: the game's end (and the service menu, which ends it), the ball's end, a tilt or slam, the
     * screen game's cap, or the game taking it back */
    if (!pm_running()) { vmr_finish("the game ended the mode"); return; }
    if (!pm_in_game()) { vmr_finish("the game is over"); return; }
    if (pm_service_presses() != vmr_svc0) { vmr_finish("the service menu was opened"); return; }
    if (vmr_sg_bits && !pm_screen_game_on()) { vmr_finish("the game took its wait back (a tilt, the ball's end or the cap)"); return; }
    if (!vmr_pics_ready) {
        now = pm_ms();                    /* the play may have begun on this very tick */
        if (vmr_set && !pm_gfx_ready(vmr_set) && now - vmr_began < VMR_PICS_WAIT_MS) return;
        vmr_pics_ready = 1;
        vmr_t0 = vmr_stat_t = now;
        if (vmr_set)
            pm_log("vm %s: pictures %s after %lu ms: the play starts", VM_FOLDER,
                   pm_gfx_ready(vmr_set) ? "on the GPU" : "still going to the GPU", now - vmr_began);
        else
            pm_log("vm %s: the play starts without its pictures", VM_FOLDER);
    }
    due = (now - vmr_t0) * 60ul / 1000ul;
    for (k = 0; k < VMR_STEPS_PER_TICK && vmr_steps < due && more; k++) {
        uint32_t in;
        if (vmr_holding()) break;
        if (vmr_replay) {
            if (vmr_steps >= vmr_nrec) { vmr_finish("out of replayed buttons"); return; }
            in = vmr_rec[vmr_steps];
        } else {
            in = vmr_buttons(k == 0) | vmr_clip_bit();
            if ((in & 7u) != vmr_last_in && vmr_nchg++ < 64)      /* the first buttons it was given, for the log */
                pm_log("vm %s: step %lu buttons %s%s%s", VM_FOLDER, (unsigned long)vmr_e.step_no,
                       in & VM_IN_LEFT ? "L" : "-", in & VM_IN_RIGHT ? "R" : "-", in & VM_IN_ACTION ? "A" : "-");
            vmr_last_in = in & 7u;
        }
        more = vm_step(&vmr_e, in);
        vmr_steps++; vmr_stat_steps++;
        vm_sound_cues(&vmr_snd, &vmr_e, vmr_e.step_no - 1);
        vmr_events();
    }
    if (vmr_steps + VMR_STEPS_PER_TICK < due && !vmr_held) {     /* far behind (a stall): the clock is not owed */
        vmr_behind += due - vmr_steps;
        vmr_t0 = now - vmr_steps * 1000ul / 60ul;
    }
    if (now - vmr_stat_t >= 60000ul) {
        pm_log("vm %s: in the last %lu ms %lu steps (60 a second is %lu), %lu dropped by stalls so far, the largest "
               "draw list %lu entries", VM_FOLDER, now - vmr_stat_t, vmr_stat_steps, (now - vmr_stat_t) * 60ul / 1000ul,
               vmr_behind, vmr_stat_max_n);
        vmr_stat_t = now; vmr_stat_steps = 0; vmr_stat_max_n = 0;
    }
    if (!more) { vmr_finish(vmr_e.outcome == 1 ? "won" : "lost"); return; }
    vmr_draw(vmr_clip >= 0 && vmr_clip_ours && pm_clip_playing());
}

static void vmr_init(void)
{
    int err = vm_load(&vmr_e, VM_PACK, (uint32_t)sizeof VM_PACK);
    vmr_pack_ok = !err;
    pa_load(&vmr_own);
    if (err) pm_log("vm %s: the engine refused its pack (%d at word %d): it will not start", VM_FOLDER, err, (int)vmr_e.err_at);
    else pm_log("vm %s: ready on %s %s - %s, %u bytes of pack, %d sound(s), %d clip(s)", VM_FOLDER, pm_game(), pm_version(),
                VM_TITLE, (unsigned)sizeof VM_PACK, VM_NSOUNDS, VM_NCLIPS);
}

static void vmr_ball_end(void)
{
    if (vmr_on) vmr_finish("the ball ended");
}

static const struct pm_mode vmr_mode = { .name = VM_TITLE, .init = vmr_init, .tick = vmr_tick, .ball_end = vmr_ball_end };
PM_REGISTER(vmr_mode);

#endif
