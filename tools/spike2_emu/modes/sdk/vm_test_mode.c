/* vm_test_mode.c - PAD-1662's proof that each video mode game kind plays on the machine.
 *
 * The video mode engine (pinball_decryptor/core/video_mode/engine/vm_engine.c, the same C the app's WebAssembly is
 * built from) linked into a mode, played by the engine's own test bot (vm_bot.c), drawn on the glass through the
 * runtime's moving pictures (pm_gfx_*, PAD-1655). It is a test instrument, not the video mode runtime (PAD-1660 owns
 * that: entry from a shot, the flipper buttons, what it pays).
 *
 * In a game, /dump/vm_test.start begins it: it reads /dump/vm_test.pack (compiler.py's pack) and loads
 * /dump/vm_test.padgfx (built with every engine source beside it: vm_engine.c includes vm_kinds2.c), a picture set naming each of the engine's atlases "a<n>" (scripts/pad1662_godzilla.py
 * makes both). /dump/vm_test.how holds "bot" (the default) or "idle" (nothing pressed). The engine steps 60 times a
 * second of the game's clock (at most 4 a tick); every step's draw list is drawn. At the end it logs
 *
 *     vm_test: END steps=N hash=H outcome=O score=S
 *
 * the native runner's own line (vmrun --bot), so a rig job compares the machine's run with the desk's step for step:
 * the same hash is the same draw list on every step. Phase starts and ends are logged as they happen. */
#include "pad_mode.h"
#include "vm_engine.h"
#include "vm_bot.h"

#define PACK_CAP (512 * 1024)
#define ATLAS_MAX 1100            /* picture atlases from 0, font atlases from 1000 (compiler.FONT_ATLAS_BASE) */

static vm_engine E;
static vm_bot B;
static char pack[PACK_CAP];
static int on, idle, set, handle[ATLAS_MAX];
static unsigned long t0, steps_done, last_check;

static void say_end(const char *why)
{
    pm_log("vm_test: END steps=%lu hash=%08lx%08lx outcome=%d score=%ld (%s)", (unsigned long)E.step_no,
           (unsigned long)(E.hash >> 32), (unsigned long)(E.hash & 0xffffffffu), (int)E.outcome, (long)E.score, why);
}
static void stop(const char *why)
{
    on = 0;
    pm_gfx_clear();
    pm_end();
    pm_log("vm_test: stops - %s", why);
}
static float fx(int32_t v) { return (float)v / 65536.0f; }
static unsigned rgb_of(uint32_t c)        /* black as 1/255 of blue: the SDK reads 0 as no tint (PAD-1660) */
{
    unsigned v = PM_RGB((c >> 24) & 0xff, (c >> 16) & 0xff, (c >> 8) & 0xff);
    return v ? v : PM_RGB(0, 0, 1);
}

static void draw(void)
{
    const pm_vm_list *l = &E.list;
    float sx = fx(l->frame.shake_x), sy = fx(l->frame.shake_y);
    unsigned i;
    if (!pm_gfx_begin()) return;
    pm_gfx_box(0, 0, (float)E.doc.stage_w, (float)E.doc.stage_h, rgb_of(l->frame.clear), 1, -1);
    for (i = 0; i < l->n; i++) {
        const pm_vm_entry *en = &l->e[i];
        if (en->tag == PM_VM_QUAD) {
            const pm_vm_quad *q = &en->u.q;
            struct pm_quad d = { 0 };
            if (q->atlas >= ATLAS_MAX || !handle[q->atlas]) continue;
            d.pic = handle[q->atlas];
            d.sx = q->sx; d.sy = q->sy; d.sw = q->sw; d.sh = q->sh;
            d.x = fx(q->x) + sx; d.y = fx(q->y) + sy;
            d.ax = fx(q->ax); d.ay = fx(q->ay);
            d.scale_x = fx(q->scale_x); d.scale_y = fx(q->scale_y);
            if (d.scale_x == 0) d.scale_x = 0.0001f;
            if (d.scale_y == 0) d.scale_y = 0.0001f;
            d.turn = fx(q->turn);
            d.alpha = (float)q->alpha / 255.0f * (float)(q->tint & 0xff) / 255.0f;
            d.tint = (q->tint | 0xffu) == 0xffffffffu ? 0 : rgb_of(q->tint);
            d.depth = (float)i;               /* the list is already in draw order */
            d.blend = q->blend == PM_BLEND_ADD ? PM_GFX_ADD : PM_GFX_NORMAL;
            pm_gfx_quad(&d);
        } else {
            const pm_vm_box *b = &en->u.b;
            pm_gfx_box(fx(b->x) + sx, fx(b->y) + sy, fx(b->w), fx(b->h), rgb_of(b->colour), (float)(b->colour & 0xff) / 255.0f,
                       (float)i);
        }
    }
    if (l->frame.flash & 0xff)
        pm_gfx_box(0, 0, (float)E.doc.stage_w, (float)E.doc.stage_h, rgb_of(l->frame.flash), (float)(l->frame.flash & 0xff) / 255.0f,
                   (float)l->n + 1);
    pm_gfx_end();
}

static void start(void)
{
    char how[16], name[8];
    long n;
    int i, k, missing = 0;
    idle = pm_trigger_text("vm_test.how", how, sizeof how) > 0 && how[0] == 'i';
    n = pm_read_file("/dump/vm_test.pack", pack, sizeof pack);
    if (n <= 0) { pm_log("vm_test: no /dump/vm_test.pack"); return; }
    k = vm_load(&E, (const uint8_t *)pack, (uint32_t)n);
    if (k) { pm_log("vm_test: the engine refused the pack (%d at word %d)", k, (int)E.err_at); return; }
    if (!pm_begin()) { pm_log("vm_test: the game would not let the mode begin"); return; }
    set = pm_gfx_load("vm_test.padgfx");
    if (!set) { stop("the picture set did not load"); return; }
    for (i = 0; i < ATLAS_MAX; i++) handle[i] = 0;
    for (i = 0; i < E.doc.npic; i++) {
        int a = E.doc.pic[i].atlas;
        if (a < 0 || a >= ATLAS_MAX || handle[a]) continue;
        pm_snprintf(name, sizeof name, "a%d", a);
        handle[a] = pm_gfx_picture(set, name);
        if (!handle[a]) missing++;
    }
    for (i = 0; i < E.doc.nfont; i++) {
        int a = E.doc.font[i].atlas;
        if (a < 0 || a >= ATLAS_MAX) continue;
        pm_snprintf(name, sizeof name, "a%d", a);
        handle[a] = pm_gfx_picture(set, name);
        if (!handle[a]) missing++;
    }
    pm_gfx_stage((unsigned)E.doc.stage_w, (unsigned)E.doc.stage_h);
    pm_gfx_cover(1, PM_RGB(0, 0, 0));
    vm_start(&E, 1, 0);
    vm_bot_init(&B, 120);
    pm_log("vm_test: begins - %ld bytes, %d pictures, %d fonts, %d phase(s), %d picture(s) missing from the set; %s",
           n, (int)E.doc.npic, (int)E.doc.nfont, (int)E.doc.nphase, missing, idle ? "nothing pressed" : "the test bot plays");
    on = 1;
    steps_done = 0;
    t0 = pm_ms();
}

static void on_tick(void)
{
    unsigned long now = pm_ms(), due;
    int k;
    if (now - last_check >= 250) {
        last_check = now;
        if (!on && pm_trigger("vm_test.start")) start();
        if (pm_trigger("vm_test.stop") && pm_running()) { if (on) say_end("vm_test.stop"); stop("vm_test.stop"); return; }
    }
    if (!on) return;
    if (!pm_running()) { on = 0; say_end("the game ended the mode"); return; }
    due = (now - t0) * 60 / 1000;
    for (k = 0; k < 4 && steps_done < due; k++) {
        uint32_t in = idle ? 0 : vm_bot_input(&B, &E);
        int more, j;
        if (idle && E.state == VM_ST_CLIP && E.state_t >= 120) in = VM_IN_CLIP_DONE;
        more = vm_step(&E, in);
        steps_done++;
        for (j = 0; j < E.nevents; j++) {
            const vm_event *ev = &E.events[j];
            if (ev->type == VM_EV_PHASE_START || ev->type == VM_EV_PHASE_WON || ev->type == VM_EV_PHASE_LOST || ev->type == VM_EV_FINISHED)
                pm_log("vm_test: E %lu %d %d %d %d", (unsigned long)E.step_no - 1, (int)ev->type, (int)ev->a, (int)ev->b, (int)ev->c);
        }
        if (!more) {
            draw();
            say_end("finished");
            pm_log("vm_test: %s", E.outcome == 1 ? "WON" : "LOST");
            on = 0;
            return;   /* the last list stays on the glass for the shot; vm_test.stop or the mode's end takes it off */
        }
    }
    draw();
}

static const struct pm_mode vm_test = { .name = "VM TEST", .tick = on_tick };
PM_REGISTER(vm_test);
