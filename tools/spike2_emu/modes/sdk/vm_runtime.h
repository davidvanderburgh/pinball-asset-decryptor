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

/* PAD-1668: how it starts and what it pays.
 *   asked      another mode of ours asks for it (vm_link.h: a blocks mode's "Play video mode" step): it begins as a
 *              LAYER over that mode (PM_LAYER_PAUSE_BELOW, so the asker stands still under it), the multiplier the
 *              asker passes in scaling what it pays; at its end the results go back through the link.
 *   pays       vm_pays.h, the app player's own calculator, from every step's events: the points are given to the
 *              player as they are earned (pm_score_add; the floor topped up at the end), each saved value it sets is
 *              written (pm_saved_put, "shared:<name>": a blocks mode's shared saved variable of that name), extra
 *              balls are given (pm_extra_ball); add-a-balls and jackpots are the asker's to use - played on its own
 *              (Start mode now), its add-a-balls start a multiball of one ball more each as it ends.
 *   meanwhile  a ball save of its own, kept up while it plays, so a ball that drains by accident is served back and
 *              does not end it (the game's ball end would end the screen game: PAD-1656). A tilt still ends it.
 *   operator   the service menu's VIDEO MODES (pm_video_modes: Off, Short, Normal, Long): Off and it is not played
 *              (an ask is answered "not played") when the mode allows it (operator.can_turn_off); Short and Long scale
 *              every phase's clock to the mode's own operator.length_pct_min / _max.
 *   levels     played again it starts a level higher (levels.carry: per player or for the whole game; levels.max_level),
 *              faster and paying more. */
#include "pad_mode.h"
#include "vm_link.h"

#ifndef VM_IDENT
#define VM_IDENT vm_unnamed
#endif
#ifndef VM_NPAYS
#define VM_NPAYS 0
#define VM_NPAY_NAMES 0
static const int32_t VM_PAYS[1] = { 0 };
static const char *const VM_PAY_NAMES[1] = { "" };
#endif
#ifndef VM_OP_CAN_OFF
#define VM_OP_CAN_OFF 1
#define VM_OP_LEN_MIN 100
#define VM_OP_LEN_MAX 100
#endif
#ifndef VM_LV_CARRY
#define VM_LV_CARRY 0
#define VM_LV_MAX 1
#endif
#define VMR_CAT2(a, b) a##b
#define VMR_CAT(a, b) VMR_CAT2(a, b)
#define VMR_LINK VMR_CAT(pad_vm_, VM_IDENT)
__attribute__((weak)) struct pad_vm_link VMR_LINK;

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
/* PAD-1835 (David's Godzilla: the game's own scoop award clip took the one video surface 65 ms into TORPEDO BAY's opening
 * clip, and the play showed black for 3 s waiting for it): a clip of ours the game's own clip takes this soon after it
 * was asked for is played again at once, once; taken later, or again, it is taken as ended at once */
#define VMR_CLIP_AGAIN_MS 1000
/* PAD-1835 (David: "at the end of the video mode, we should show the total score you got for that in the final frames
 * before it goes back to the game"): the play's last frame stays this long with the points it paid over it */
#define VMR_TOTAL_MS 3000ul
#define VMR_TOTAL_FADE_MS 250ul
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
static unsigned vmr_clip_taken;          /* PAD-1835: pm_clip_taken() when it was asked for */
static int vmr_clip_again;               /* PAD-1835: played again once already */
/* PAD-1835: the play is over and its total is on the glass (when; 0 not), and why it ended */
static unsigned long vmr_total_at;
static const char *vmr_total_why;
/* the proof's replay and holds */
static unsigned char vmr_rec[VMR_REPLAY_CAP];
static unsigned long vmr_nrec, vmr_hold[VMR_HOLDS_MAX];
static int vmr_replay, vmr_nhold, vmr_held;
static uint32_t vmr_last_in;
static unsigned vmr_svc0;
/* PAD-1672: the button that plays Action's part. A cabinet with no Action button (The Beatles, Iron Maiden, Jurassic
 * Park The Pin, Star Wars ELG: buttons.cfg names none, so pm_input's Action is never known) plays it with Start, which
 * a screen game hides from the game too (and the game's add a player is held while it lasts, PAD-1656). */
static int vmr_act = PM_BTN_ACTION;
/* PAD-1668: what it pays, the ask it answers, its levels, the ball save */
#define VMR_LAYER_PRIO 240       /* over any mode of ours that asked for it */
#define VMR_SAVE_EVERY_MS 10000ul
#define VMR_SAVE_S 20
static vm_pay_table vmr_pt;
static vm_pays vmr_py;
static long long vmr_paid;
static int vmr_asked, vmr_layer, vmr_len_pct = 100, vmr_save_said;
static int vmr_waiting, vmr_wait_said;   /* PAD-1785: begun, waiting for the ball to be held */
static int vmr_lit_mult[5];              /* PAD-1801: lit for player p to start at the scoop (its multiplier; 0 not lit) */
static int vmr_lit_asked;                /* PAD-1801: the mode that asked is not answered yet (VMR_LIT_ANSWER_MS) */
static int vmr_lit_for_ask[5];           /* PAD-1831: lit for player p because a mode of ours asked for it */
static int vmr_for_ask;                  /* PAD-1831: this play is one a mode asked for (answered "lit" before it began) */
static unsigned long vmr_lit_at;
#define VMR_LIT_ANSWER_MS 2000ul         /* a ball shot into the scoop settles about 0.8 s after the shot */
static int vmr_prompt_font, vmr_prompt_up;   /* PAD-1801: the prompt's font in the set; 1 shown, -1 none on this game */
static char vmr_prompt_lamps[512];   /* PAD-1801: the scoop's inserts it flashes, comma-separated */
static unsigned vmr_ask_no;
static unsigned long vmr_save_t;
static int32_t vmr_len0[VM_MAX_PHASES];
static int vmr_plays[5], vmr_plays_all, vmr_was_in_game;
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
static int vmr_draw_list(int blank)     /* the list, begun and not ended (PAD-1835: the total goes over it); 1 = open */
{
    const pm_vm_list *l = &vmr_e.list;
    float sx = vmr_fx(l->frame.shake_x), sy = vmr_fx(l->frame.shake_y);
    unsigned i;
    if (!pm_gfx_begin()) return 0;
    if (blank) {                          /* a clip of the mode's own is on the glass: nothing of ours over it */
        pm_gfx_cover(0, 0);
        return 1;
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
    if (l->n > vmr_stat_max_n) vmr_stat_max_n = l->n;
    if (l->n > vmr_max_n_all) vmr_max_n_all = l->n;
    return 1;
}

static void vmr_draw(int blank)
{
    if (vmr_draw_list(blank)) pm_gfx_end();
}

/* Every way a play ends comes here: nothing of it stays behind. */
/* PAD-1668: the points earned since the last tick go to the player */
static void vmr_pay_points(void)
{
    if (vmr_py.points > vmr_paid) {
        unsigned p = pm_player();
        if (p >= 1 && p <= 4) pm_score_add(p, (uint64_t)(vmr_py.points - vmr_paid));
        vmr_paid = vmr_py.points;
    }
}

/* PAD-1668: the asker hears how it went (played: 1 to its end, 0 not played, -1 cut short) */
static void vmr_answer(int played)
{
    struct pad_vm_link *k = &VMR_LINK;
    k->played = played;
    k->won = vmr_py.outcome == 1;
    k->phases_won = vmr_py.phases_won; k->phases_lost = vmr_py.phases_lost;
    k->score = vmr_py.video_score; k->kills = vmr_py.kills; k->pickups = vmr_py.pickups;
    k->best_combo = vmr_py.best_combo;
    k->add_a_balls = vmr_py.add_a_balls; k->extra_balls = vmr_py.extra_balls; k->jackpots = vmr_py.jackpots;
    k->multiplier = vmr_py.multiplier; k->points = vmr_py.points;
    k->won_mask = vmr_py.won_mask; k->lost_mask = vmr_py.lost_mask;
    if (vmr_asked) {
        k->answered = vmr_ask_no;
        pm_log("vm %s: answered the mode that asked: %s, %d phase(s) won, %d lost, %lld points, %d add-a-ball(s), "
               "%d extra ball(s), %d jackpot(s)", VM_FOLDER, played > 1 ? "lit - it plays when the ball lands in the scoop"
               : played > 0 ? (k->won ? "won" : "lost")
               : played < 0 ? "cut short" : "not played", k->phases_won, k->phases_lost, (long long)k->points, k->add_a_balls,
               k->extra_balls, k->jackpots);
    }
}

/* PAD-1668: what it pays at its end: the floor (vm_pays_step topped it up on FINISHED), saved values, extra balls */
static void vmr_pay_end(void)
{
    unsigned p = pm_player();
    int i;
    vmr_pay_points();
    for (i = 0; i < VM_NPAY_NAMES && i < VM_PAYS_NAMES; i++)
        if ((vmr_py.saved_set >> i) & 1u)
            pm_log("vm %s: saved value %s = %lld for player %u: %s", VM_FOLDER, VM_PAY_NAMES[i], (long long)vmr_py.saved[i],
                   p, pm_saved_put(VM_PAY_NAMES[i], p, vmr_py.saved[i]) ? "kept" : "not kept (no saved progress on this card)");
    for (i = 0; i < vmr_py.extra_balls && i < 9; i++)
        if (!pm_extra_ball()) { pm_log("vm %s: an extra ball earned, but this game would not give it", VM_FOLDER); break; }
    pm_log("vm %s: paid %lld points (x%d in, level %d), %d add-a-ball(s), %d extra ball(s), %d jackpot(s), %d phase(s) won, "
           "%d lost", VM_FOLDER, (long long)vmr_py.points, vmr_py.mult, vmr_py.level, vmr_py.add_a_balls, vmr_py.extra_balls,
           vmr_py.jackpots, vmr_py.phases_won, vmr_py.phases_lost);
}

static void vmr_prompt_hide(const char *why);
static void vmr_finish(const char *why)
{
    unsigned back;
    int played, standalone_mb = 0;
    if (!vmr_on) return;
    vmr_on = 0;
    vmr_total_at = 0;                    /* PAD-1835 */
    vmr_prompt_hide(vmr_waiting ? "it ended unplayed" : "the play ended");
    vmr_say_end(why);
    /* PAD-1669: what the play cost, for the editor's budget meter (the minute lines miss a play under a minute) */
    pm_log("vm %s: the play: %lu steps, %lu dropped by stalls, the largest draw list %lu entries", VM_FOLDER,
           vmr_steps, vmr_behind, vmr_max_n_all);
    played = vmr_py.finished ? 1 : vmr_waiting ? 0 : -1;   /* PAD-1785: ended while it waited for the ball */
    if (vmr_waiting) pm_log("vm %s: not played - it ended while it waited for the ball", VM_FOLDER);
    vmr_waiting = 0;
    if (played > 0) vmr_pay_end();
    else vmr_pay_points();               /* cut short: what it earned so far stays given; no floor */
    /* PAD-1831 (David's Godzilla: MYSTERY VIDEO's play ended with the scoop kicking the ball out AND a second ball
     * launched): a play a mode asked for keeps its add-a-balls for that mode, as it did before PAD-1801 lit it at the
     * scoop and answered the ask early; only a play started on its own (Start mode now) makes them a multiball */
    if (!vmr_asked && !vmr_for_ask && played > 0 && vmr_py.add_a_balls > 0) standalone_mb = 1 + vmr_py.add_a_balls;
    else if (vmr_for_ask && played > 0 && vmr_py.add_a_balls > 0)
        pm_log("vm %s: its %d add-a-ball(s) were for the mode that asked for it (that mode was answered when it was lit): "
               "no multiball of its own", VM_FOLDER, vmr_py.add_a_balls);
    vmr_for_ask = 0;
    vm_pays_lengths(&vmr_e, vmr_len0, 100);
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
    vmr_answer(played);
    vmr_asked = 0;
    if (standalone_mb)                   /* played on its own: its add-a-balls are a multiball of its own */
        pm_log("vm %s: played on its own - a multiball of %d balls for its add-a-balls: %s", VM_FOLDER, standalone_mb,
               pm_multiball_start((unsigned)standalone_mb, 10) ? "served" : "refused");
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

/* PAD-1668: the operator's VIDEO MODES: -1 off (when the mode may be turned off), else the phases' length in % */
static int vmr_operator_pct(void)
{
    int v = pm_video_modes();            /* 0 Off, 1 Short, 2 Normal, 3 Long */
    if (v == 0) return VM_OP_CAN_OFF ? -1 : 100;
    if (v == 1) return VM_OP_LEN_MIN;
    if (v == 3) return VM_OP_LEN_MAX;
    return 100;
}

/* PAD-1668: the level this play starts at (levels.carry: none, per player, for the whole game), and one more play */
static int vmr_next_level(void)
{
    unsigned p = pm_player();
    int n = VM_LV_CARRY == 1 ? (p <= 4 ? vmr_plays[p] : 0) : VM_LV_CARRY == 2 ? vmr_plays_all : 0;
    if (p <= 4) vmr_plays[p]++;
    vmr_plays_all++;
    return n < VM_LV_MAX - 1 ? n : VM_LV_MAX - 1;
}

/* PAD-1785 (David's Godzilla LE: a mystery award from the flashing maser shot started Titan Clash at once, the flippers
 * went off with the ball rolling, it drained 2.8 s later and ended his game before the play was seen): the play waits
 * for the ball. Until it is held - in the scoop (held for us as it lands) or the shooter lane (a ball save's serve) -
 * the flippers and buttons stay the player's, the game plays on, and a ball save of ours is kept up, so a drain is
 * served back to the lane and the play begins there. Then the screen game, the engine's clock and its sound. */
static void vmr_save_renew(unsigned long now)
{
    if (pm_balls_in_play() >= 2) return; /* the game's multiball: a save of ours would keep it going */
    if (!vmr_save_t || now - vmr_save_t >= VMR_SAVE_EVERY_MS) {   /* PAD-1668: a drain by accident is served back */
        int ok = pm_ball_save(VMR_SAVE_S);
        vmr_save_t = now ? now : 1;
        if (!ok && !vmr_save_said++) pm_log("vm %s: no ball save on this game: a ball that drains ends it", VM_FOLDER);
    }
}

/* PAD-1801: while the mode is lit (below, vmr_light) the player is shown where to start it, the way the other custom
 * modes show theirs. The inserts the game names for its scoop run a light pattern of their own: a quick chase along them
 * twice, then two flashes of them all and a beat dark, over and over - nothing the game lights there looks like it.
 * On a game whose HUD takes a mode's own (Godzilla) the mode's HUD object is up too: its title, SHOOT THE SCOOP and
 * its badge at the screen's edges. A banner across the screen comes only when the mode's maker asks for it
 * (operator.wait_banner: VM_OP_WAIT_BANNER; the build then packs the prompt font first in the set, so it is on the
 * GPU before the art). All of it comes down the moment the play starts or it ends unplayed. A game with no scoop we
 * can hold a ball in shows none of it. */
#ifndef VM_OP_WAIT_BANNER
#define VM_OP_WAIT_BANNER 0
#endif
#define VMR_PROMPT_WORDS "SHOOT THE SCOOP"
#define VMR_PROMPT_RGB PM_RGB(255, 210, 40)
#define VMR_TOTAL_WORDS "TOTAL"           /* PAD-1835: over the points the play paid, at its end */
#define VMR_CUE_CHASE_RGB PM_RGB(0, 190, 255)
#define VMR_CUE_FLASH_RGB PM_RGB(255, 255, 255)
#define VMR_CUE_STEP_MS 90ul
#define VMR_CUE_LAMPS 8
#define VMR_HUD "PadMode_" VM_FOLDER "_Hud"
static int vmr_cue_lamp[VMR_CUE_LAMPS], vmr_cue_n;
static unsigned vmr_cue_said[VMR_CUE_LAMPS];
static void *vmr_hud;                     /* the mode's HUD object (0 = not found yet, or this card has none) */
static int vmr_hud_shown = -1;
static void *vmr_hud_title, *vmr_hud_line; /* PAD-1886: its two lines in the middle (Texts: written, not hidden) */
static int vmr_hud_words = -1;            /* PAD-1886: 1 its lines written, 0 blanked while the middle is taken */
static unsigned long vmr_free_since;      /* PAD-1886: when the middle was last seen clear; 0 = taken now */
/* PAD-1886: the middle free this long before its lines come back - longer than a note's own settle (KIT_CLEAR_MS),
 * so a note waiting for the same gap has it first, and a gap of a frame between two of the game's displays (17 ms on
 * David's Godzilla) never flashes them */
#define VMR_FREE_MS 500ul
#define VMR_HUD_LINE "SHOOT THE SCOOP"   /* the line the card build gives it (video_mode_build.hud_spec) */
static unsigned vmr_hud_tries;

static int vmr_has_scoop(const char *s)   /* "SCOOP" in an insert's name, any case */
{
    static const char w[] = "SCOOP";
    int i;
    for (; s && *s; s++) {
        for (i = 0; w[i] && s[i] && (s[i] >= 'a' && s[i] <= 'z' ? s[i] - 32 : s[i]) == w[i]; i++) {}
        if (!w[i]) return 1;
    }
    return 0;
}

/* scoop insert k's colour t ms into the pattern: the chase (two passes, one insert at a time), then two flashes */
static unsigned vmr_cue_rgb(int k, unsigned long t)
{
    unsigned long chase = VMR_CUE_STEP_MS * (unsigned long)vmr_cue_n * 2ul, f;
    t %= chase + 700ul;
    if (t < chase) return (int)((t / VMR_CUE_STEP_MS) % (unsigned long)vmr_cue_n) == k ? VMR_CUE_CHASE_RGB : 0;
    f = t - chase;
    return f < 120ul || (f >= 240ul && f < 360ul) ? VMR_CUE_FLASH_RGB : 0;
}

/* PAD-1886: a blocks mode's HUD with words in the middle (intricate_kit.h); none in a mode.so with no blocks mode */
__attribute__((weak, visibility("hidden"))) int kit_middle_busy(void);

/* PAD-1886: the middle of the glass is someone else's - an award or effect of the game's, a screen of one of its modes
 * with its words up, or a note or mode of ours. One text at a time (David, 2026-12-03, of GODZILLA: TORPEDO BAY / SHOOT
 * THE SCOOP stacked on EBIRAH's note and the game's TAIL WHIPS award): the lit reminder is the one that waits */
static int vmr_middle_taken(void)
{
    return pm_display_covered() || pm_game_words() || (kit_middle_busy && kit_middle_busy());
}

/* every tick: find the mode's HUD object (built visible: hidden the moment it is found) and show it only while the
 * mode is lit; its title and line only while nothing else has the middle (PAD-1886), its VIDEO MODE LIT badge on the
 * left edge all the while */
static void vmr_hud_tick(void)
{
    int want, words;
    if (!vmr_hud) {
        void *n;
        if (!pm_can(PM_CAN_SCREENS) || (vmr_hud_tries++ % 30u) != 0) return;
        vmr_hud = pm_node("hud", VMR_HUD);
        if (!vmr_hud) return;
        n = pm_node("hud", VMR_HUD "." VMR_HUD "_Timer2");
        if (n) pm_show(n, 0);
        n = pm_text("hud", VMR_HUD "." VMR_HUD "_Timer." VMR_HUD "_Timer_Num");
        if (n) pm_set_text(n, " ");
        vmr_hud_title = pm_text("hud", VMR_HUD "." VMR_HUD "_Title");
        vmr_hud_line = pm_text("hud", VMR_HUD "." VMR_HUD "_Line");
        vmr_hud_shown = -1;
        vmr_hud_words = -1;
    }
    want = vmr_prompt_up > 0;
    words = 0;
    if (!want || vmr_middle_taken()) vmr_free_since = 0;
    else {
        unsigned long now = pm_ms();
        if (!vmr_free_since) vmr_free_since = now ? now : 1;
        words = now - vmr_free_since >= VMR_FREE_MS || vmr_hud_words < 0;
    }
    if (want && words != vmr_hud_words) {
        if (vmr_hud_title) pm_set_text(vmr_hud_title, words ? VM_TITLE : " ");
        if (vmr_hud_line) pm_set_text(vmr_hud_line, words ? VMR_HUD_LINE : " ");
        if (vmr_hud_words >= 0)
            pm_log("vm %s: its HUD's lines %s", VM_FOLDER, words ? "are back - the middle of the screen is free"
                                                                  : "wait - something else has the middle of the screen");
        vmr_hud_words = words;
    }
    if (want == vmr_hud_shown) return;
    pm_show(vmr_hud, want);
    if (want || vmr_hud_shown > 0) pm_log("vm %s: its HUD object %s", VM_FOLDER, want ? "is up while it is lit" : "comes down");
    vmr_hud_shown = want;
}

static float vmr_fit(const char *s, float size, float room)   /* the size that keeps s inside room */
{
    float w = pm_gfx_text_width(vmr_prompt_font, s, size);
    return w > room && w > 0 ? size * room / w : size;
}

/* PAD-1835: n with a comma every three digits */
static void vmr_commas(long long n, char *out, unsigned room)
{
    char d[32];
    unsigned i = 0, o = 0, k;
    unsigned long long u = n < 0 ? (unsigned long long)-n : (unsigned long long)n;
    do { d[i++] = (char)('0' + u % 10u); u /= 10u; } while (u && i < sizeof d);
    if (n < 0 && o + 1 < room) out[o++] = '-';
    for (k = i; k > 0 && o + 1 < room; k--) {
        out[o++] = d[k - 1];
        if (k > 1 && (k - 1) % 3 == 0 && o + 1 < room) out[o++] = ',';
    }
    out[o] = 0;
}

/* PAD-1835: the play's last frame with the points it paid over it, a band across the middle that fades in */
static void vmr_total_draw(unsigned long now)
{
    float W = (float)vmr_e.doc.stage_w, H = (float)vmr_e.doc.stage_h, y0, bh, a, z = (float)vmr_e.list.n + 2;
    char num[40];
    unsigned long t = now - vmr_total_at;
    if (!vmr_draw_list(0)) return;
    a = t >= VMR_TOTAL_FADE_MS ? 1.0f : (float)t / (float)VMR_TOTAL_FADE_MS;
    y0 = H * 0.32f; bh = H * 0.36f;
    vmr_commas(vmr_py.points, num, sizeof num);
    pm_gfx_box(0, y0, W, bh, PM_RGB(0, 0, 1), 0.78f * a, z);
    pm_gfx_box(0, y0, W, H * 0.006f, VMR_PROMPT_RGB, a, z + 1);
    pm_gfx_box(0, y0 + bh - H * 0.006f, W, H * 0.006f, VMR_PROMPT_RGB, a, z + 1);
    pm_gfx_text(vmr_prompt_font, VMR_TOTAL_WORDS, W / 2, y0 + bh * 0.10f, vmr_fit(VMR_TOTAL_WORDS, bh * 0.24f, W * 0.92f),
                PM_ALIGN_CENTER, PM_RGB(255, 255, 255), a, z + 2);
    pm_gfx_text(vmr_prompt_font, num, W / 2, y0 + bh * 0.40f, vmr_fit(num, bh * 0.48f, W * 0.92f), PM_ALIGN_CENTER,
                VMR_PROMPT_RGB, a, z + 2);
    pm_gfx_end();
}

static void vmr_banner(unsigned long now)  /* the banner, when the mode asked for it */
{
    float W = (float)vmr_e.doc.stage_w, H = (float)vmr_e.doc.stage_h, y0, bh, a;
    unsigned long ph;
    if (!VM_OP_WAIT_BANNER || !vmr_prompt_font || W < 16 || H < 16 || !pm_gfx_begin()) return;
    ph = (now - vmr_began) % 1000ul;      /* the words breathe once a second */
    a = 0.4f + 0.6f * (float)(ph < 500ul ? ph : 1000ul - ph) / 500.0f;
    y0 = H * 0.60f; bh = H * 0.30f;
    pm_gfx_cover(0, 0);
    pm_gfx_box(0, y0, W, bh, PM_RGB(0, 0, 1), 0.72f, 0);
    pm_gfx_box(0, y0, W, H * 0.006f, VMR_PROMPT_RGB, 1, 1);
    pm_gfx_box(0, y0 + bh - H * 0.006f, W, H * 0.006f, VMR_PROMPT_RGB, 1, 1);
    pm_gfx_text(vmr_prompt_font, VM_TITLE, W / 2, y0 + bh * 0.10f, vmr_fit(VM_TITLE, bh * 0.26f, W * 0.92f),
                PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 2);
    pm_gfx_text(vmr_prompt_font, VMR_PROMPT_WORDS, W / 2, y0 + bh * 0.42f, vmr_fit(VMR_PROMPT_WORDS, bh * 0.44f, W * 0.92f),
                PM_ALIGN_CENTER, VMR_PROMPT_RGB, a, 2);
    pm_gfx_end();
}

static void vmr_prompt_show(void)
{
    unsigned long now = pm_ms();
    int i;
    if (vmr_prompt_up < 0) return;
    if (!vmr_prompt_up) {
        int n = pm_lamp_count();
        unsigned o = 0;
        if (!pm_can(PM_CAN_SCOOP)) {
            vmr_prompt_up = -1;
            pm_log("vm %s: no scoop cue - this game has no scoop to hold the ball in", VM_FOLDER);
            return;
        }
        vmr_prompt_lamps[0] = 0;
        vmr_cue_n = 0;
        for (i = 0; i < n && vmr_cue_n < VMR_CUE_LAMPS; i++) {
            const char *nm = pm_lamp_at(i, 0);
            unsigned L = 0;
            if (!vmr_has_scoop(nm)) continue;
            while (nm[L]) L++;
            if (o + L + 2 >= sizeof vmr_prompt_lamps) break;
            if (o) vmr_prompt_lamps[o++] = ',';
            while (*nm) vmr_prompt_lamps[o++] = *nm++;
            vmr_prompt_lamps[o] = 0;
            vmr_cue_said[vmr_cue_n] = 0xffffffffu;
            vmr_cue_lamp[vmr_cue_n++] = i;
        }
        vmr_prompt_up = 1;
        pm_log("vm %s: while it is lit: %d scoop insert(s) run its light pattern%s%s; %s; %s", VM_FOLDER,
               vmr_cue_n, vmr_cue_n ? ": " : "", vmr_prompt_lamps,
               vmr_hud ? "its HUD object shows" : "no HUD object on this card",
               !VM_OP_WAIT_BANNER ? "no banner (the mode did not ask for one)"
               : !vmr_on ? "no banner while it is only lit (the game's screen stays the game's)"
               : vmr_prompt_font ? "the SHOOT THE SCOOP banner is on the screen"
               : "a banner was asked for, but the set has no prompt font");
    }
    for (i = 0; i < vmr_cue_n; i++) {         /* only a change reaches the game */
        unsigned c = vmr_cue_rgb(i, now - vmr_began);
        if (c != vmr_cue_said[i]) { pm_lamp_paint(vmr_cue_lamp[i], c); vmr_cue_said[i] = c; }
    }
    vmr_banner(now);
}

static void vmr_prompt_hide(const char *why)
{
    int was = vmr_prompt_up;
    vmr_prompt_up = 0;
    if (was <= 0) return;
    if (vmr_prompt_lamps[0]) pm_lamp_release(vmr_prompt_lamps);
    vmr_prompt_lamps[0] = 0;
    vmr_cue_n = 0;
    if (VM_OP_WAIT_BANNER) pm_gfx_clear();
    vmr_hud_tick();
    pm_log("vm %s: the scoop cue ends - %s", VM_FOLDER, why);
}

/* 1 = the play has the screen (or the game would not wait, and it plays on under the mode) */
static int vmr_try_go(void)
{
    unsigned bits = pm_screen_game(PM_SG_WHEN_HELD);
    unsigned long now = pm_ms();
    int held;
    if (bits == PM_SG_WAITING) {
        if (!vmr_wait_said++)
            pm_log("vm %s: waits for the ball (it is in play): the flippers stay the player's until it lands in the "
                   "scoop or waits in the shooter lane", VM_FOLDER);
        return 0;
    }
    vmr_waiting = 0;
    vmr_prompt_hide("the play starts");
    vmr_sg_bits = (int)bits;
    if (!vmr_sg_bits) pm_log("vm %s: the game would not wait (no screen game): it plays on under the mode", VM_FOLDER);
    held = pm_ball_held();
    pm_log("vm %s: the play starts %lu ms after it began - screen game bits 0x%x, the ball %s", VM_FOLDER,
           now - vmr_began, vmr_sg_bits, held == PM_HELD_SCOOP ? "held in the scoop"
           : held == PM_HELD_LANE ? "in the shooter lane" : held < 0 ? "where this game cannot tell" : "in play");
    vm_sound_start(&vmr_snd);
    vmr_began = vmr_t0 = vmr_stat_t = now;   /* the pictures' wait and the clock from here */
    vmr_pay_points();                    /* its start_score */
    return 1;
}

/* 1 = begun. mult: the multiplier passed in (1 none). asked: another mode of ours asked (it runs over it, a layer) */
static int vmr_begin(const char *why, int mult, int asked)
{
    char line[96];
    long seed = VM_SEED, level = 0, offset = -1;
    int i, missing = 0, layer;
    char name[8];
    if (vmr_on) return 0;
    if (!vmr_pack_ok) { pm_log("vm %s: not started (%s): its pack did not load at boot", VM_FOLDER, why); return 0; }
    if (!pm_in_game()) { pm_log("vm %s: not started (%s): only in a game", VM_FOLDER, why); return 0; }
    vmr_len_pct = vmr_operator_pct();
    if (vmr_len_pct < 0) { pm_log("vm %s: not started (%s): the operator's VIDEO MODES is Off", VM_FOLDER, why); return 0; }
    layer = pm_other_running() || pm_layers() > 0;
    if (layer ? !pm_begin_layer(VMR_LAYER_PRIO, PM_LAYER_PAUSE_BELOW) : !pm_begin()) {
        pm_log("vm %s: not started (%s): another mode of ours is running", VM_FOLDER, why);
        return 0;
    }
    vmr_layer = layer;
    vmr_asked = asked;
    pm_running_name(VM_TITLE);
    level = vmr_next_level();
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
    vmr_act = pm_input()->b[PM_BTN_ACTION].known || !pm_input()->b[PM_BTN_START].known ? PM_BTN_ACTION : PM_BTN_START;
    if (vmr_act == PM_BTN_START)
        pm_log("vm %s: this cabinet has no Action button: Start plays its part", VM_FOLDER);
    vmr_svc0 = pm_service_presses();
    vmr_sg_bits = 0;
    /* PAD-1785: asked first: a ball held now gets the screen game at once (it is safe); one in play starts the wait, so a
     * ball that settles in the scoop while the pictures load is held. The pictures then load with the flippers still
     * the player's (30 MB took 2.15 s on David's Godzilla), and the play itself starts in vmr_try_go. */
    pm_screen_game(PM_SG_WHEN_HELD);
    if (vmr_set) pm_log("vm %s: its pictures were loaded while it was lit", VM_FOLDER);   /* PAD-1831 */
    else vmr_set = pm_gfx_load(VM_FOLDER ".padgfx");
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
    vmr_prompt_font = vmr_set ? pm_gfx_font(vmr_set, "vm_prompt") : 0;   /* PAD-1801 (video_mode_build PROMPT_FONT) */
    if (offset >= 0) vm_set_audio_offset(&vmr_e, (int32_t)offset);
    else vm_sound_calibrate(&vmr_e);
    vm_pays_lengths(&vmr_e, vmr_len0, vmr_len_pct);
    vm_start(&vmr_e, (uint32_t)seed, (int32_t)level);
    vm_pays_begin(&vmr_py, &vmr_pt, mult, (int32_t)level, vmr_e.doc.sps);
    vmr_paid = 0;
    vmr_save_t = 0; vmr_save_said = 0; vmr_wait_said = 0;
    vmr_on = 1; vmr_finished = 0; vmr_pics_ready = 0; vmr_total_at = 0;
    vmr_steps = 0; vmr_behind = 0; vmr_max_n_all = 0;
    vmr_clip = -1; vmr_clip_ours = 0; vmr_last_in = 0; vmr_nchg = 0;
    vmr_began = vmr_t0 = vmr_stat_t = pm_ms();
    vmr_stat_steps = 0; vmr_stat_max_n = 0;
    pm_log("vm %s: begins (%s) - %s, seed %ld level %ld, %d phase(s), %d picture(s), %d font(s), %s; %s", VM_FOLDER,
           why, VM_TITLE, seed, level, (int)vmr_e.doc.nphase, (int)vmr_e.doc.npic, (int)vmr_e.doc.nfont,
           vmr_set ? (missing ? "SOME MISSING from the set" : "every one in the set") : "NO picture set",
           vmr_replay ? "buttons from the replay" : "the cabinet's buttons");
    if (vmr_replay) pm_log("vm %s: replay of %lu steps, %d hold(s)", VM_FOLDER, vmr_nrec, vmr_nhold);
    pm_log("vm %s: %s; pays %s (x%d in), the phases' clocks at %d%%", VM_FOLDER,
           layer ? "runs as a layer over the mode of ours running (it stands still under it)" : "runs as the mode of ours",
           VM_NPAYS ? "as its document says" : "its score", vmr_py.mult, vmr_len_pct);
    vmr_waiting = 1;
    vmr_prompt_up = 0;
    if (!vmr_try_go()) vmr_prompt_show();
    return 1;
}

/* PAD-1801 (David, after a game on his Godzilla LE where a mystery award at the maser started a play that waited 29 s
 * for the scoop - his other modes paused, MYSTERY VIDEO blocking the game's modes and shots, a ball save renewed every
 * 10 s: "I would like it to operate such that when I hit the mazer target and enable video mode, it doesn't hold up
 * the whole machine and just have ball saver going until I hit the scoop. It should just say video mode is lit and
 * then I should continue to operate everything else as normal unless I hit the scoop to start the video mode"):
 * asked for, or started, with the ball rolling on a game whose scoop we can hold, the mode is only LIT for the player
 * up. Nothing of it runs: no layer, nothing paused, no ball save, no screen game. A mode that asked is answered at
 * once (played 2, vm_link.h), so it ends as it would after a play and the game is the game again. The scoop's inserts
 * run its light pattern and its HUD object is up (VIDEO MODE / LIT) while that player is up. The ball that lands in
 * the scoop is held for it and the play begins there; it stays lit through the ball's end until it is played or the
 * game ends. A game with no scoop to hold the ball in waits for the ball as before (PAD-1785). */
static void vmr_answer_now(int played)   /* the mode that asked hears now, with nothing played */
{
    vm_pays_begin(&vmr_py, &vmr_pt, 1, 0, vmr_e.doc.sps);
    vmr_asked = 1;
    vmr_answer(played);
    vmr_asked = 0;
}

/* PAD-1831 (David: "it takes a good three seconds and the screen is locked up as soon as I hit the ball in the scoop
 * when video mode is ready"): the play read its pictures from the card at the scoop (2.4 s for 40 MB) and sent them to
 * the GPU (0.85 s) with the flippers already its own. While it is lit they are read on a thread of the runtime's and
 * sent to the GPU a little a frame, so the ball in the scoop starts the play at once. */
static void vmr_pics_ahead(void)
{
    if (vmr_set || vmr_on) return;
    if (pm_gfx_preload(VM_FOLDER ".padgfx") != 2) return;
    vmr_set = pm_gfx_load(VM_FOLDER ".padgfx");
    if (vmr_set) pm_log("vm %s: its pictures were read while it is lit; they go to the GPU a little a frame", VM_FOLDER);
}

static void vmr_pics_let_go(void)
{
    if (!vmr_on && vmr_set) { pm_gfx_free(vmr_set); vmr_set = 0; }
    pm_gfx_unpreload(VM_FOLDER ".padgfx");
}

static void vmr_unlight(const char *why)
{
    int p, any = 0;
    for (p = 0; p < 5; p++) { any |= vmr_lit_mult[p] != 0; vmr_lit_mult[p] = 0; vmr_lit_for_ask[p] = 0; }
    vmr_pics_let_go();
    pm_scoop_lit(0);
    vmr_prompt_hide(why);
    if (vmr_lit_asked) { vmr_lit_asked = 0; vmr_answer_now(0); }
    if (any) pm_log("vm %s: no longer lit - %s", VM_FOLDER, why);
}

static int vmr_light(const char *why, int mult, int asked)
{
    unsigned p = pm_player();
    if (p > 4) p = 0;
    if (!vmr_pack_ok) { pm_log("vm %s: not started (%s): its pack did not load at boot", VM_FOLDER, why); return 0; }
    if (vmr_operator_pct() < 0) { pm_log("vm %s: not started (%s): the operator's VIDEO MODES is Off", VM_FOLDER, why); return 0; }
    if (mult < 1) mult = 1;
    if (vmr_lit_mult[p]) {                /* lit already: this ask adds to it and is answered at once */
        if (mult > vmr_lit_mult[p]) vmr_lit_mult[p] = mult;
        vmr_lit_for_ask[p] |= asked;
        pm_log("vm %s: lit already for player %u (%s) - x%d in", VM_FOLDER, p, why, vmr_lit_mult[p]);
        if (asked) vmr_answer_now(2);
        return 1;
    }
    vmr_lit_mult[p] = mult;
    vmr_lit_for_ask[p] = asked;
    vmr_lit_at = pm_ms();
    vmr_lit_asked = asked;
    pm_log("vm %s: lit (%s) for player %u, x%d in - the game plays on as normal: nothing of ours paused, no ball save, "
           "the flippers and the game's modes the player's; it starts when the ball lands in the scoop%s", VM_FOLDER, why,
           p, mult, asked ? " (a ball already on its way there in the next 2 s plays it for the mode that asked)" : "");
    return 1;
}

/* asked or started: lit while the ball rolls (a game with a scoop to hold it in), begun at once when it is held */
static int vmr_start(const char *why, int mult, int asked)
{
    unsigned p = pm_player();
    int was;
    if (p > 4) p = 0;
    if (vmr_pack_ok && pm_in_game() && pm_can(PM_CAN_SCOOP) && pm_ball_held() == 0) return vmr_light(why, mult, asked);
    was = vmr_lit_mult[p];                /* lit already and the ball is held now: this is its play */
    vmr_for_ask = asked || (was && vmr_lit_for_ask[p]);
    if (was) {
        vmr_lit_mult[p] = 0;
        pm_scoop_lit(0);
        vmr_prompt_hide("the play starts");
        if (was > mult) mult = was;
        if (vmr_lit_asked) { vmr_lit_asked = 0; vmr_answer_now(2); }   /* the older ask: this play answers the new one */
    }
    if (vmr_begin(why, mult, asked)) { vmr_lit_for_ask[p] = 0; return 1; }
    vmr_lit_mult[p] = was;
    vmr_for_ask = 0;
    return 0;
}

/* every tick while it is lit and not running: the mode that asked hears it is lit once the ball has had its time to
 * reach the scoop; the cue for the player it is lit for; the play when the scoop has the ball */
static void vmr_lit_tick(void)
{
    unsigned p = pm_player();
    unsigned long now = pm_ms();
    int m, asked = vmr_lit_asked;
    if (!pm_in_game()) { vmr_unlight("the game is over"); return; }
    vmr_pics_ahead();                     /* PAD-1831 */
    if (p > 4) p = 0;
    m = vmr_lit_mult[p];
    if (m && pm_balls_in_play() < 2 && pm_scoop_lit(1) && pm_scoop_lit_held()) {
        vmr_lit_mult[p] = 0;
        vmr_lit_asked = 0;
        vmr_for_ask = vmr_lit_for_ask[p];
        vmr_lit_for_ask[p] = 0;
        vmr_prompt_hide("the play starts");
        pm_log("vm %s: the ball is in the scoop %lu ms after it was lit - its play begins%s", VM_FOLDER, now - vmr_lit_at,
               asked ? " for the mode that asked" : "");
        if (!vmr_begin("lit, the ball in the scoop", m, asked)) {
            vmr_lit_mult[p] = m;
            vmr_lit_for_ask[p] = vmr_for_ask;
            vmr_for_ask = 0;
            if (asked) vmr_answer_now(0);
        }
        pm_scoop_lit(0);
        return;
    }
    if (asked && now - vmr_lit_at >= VMR_LIT_ANSWER_MS) {   /* it ends, and the game is the game again */
        vmr_lit_asked = 0;
        vmr_answer_now(2);
    }
    if (!m || vmr_lit_asked || pm_balls_in_play() >= 2) {
        if (pm_balls_in_play() >= 2 || !m) pm_scoop_lit(0);
        if (vmr_prompt_up > 0)
            vmr_prompt_hide(!m ? "another player is up" : "a multiball - it starts at the scoop when one ball is left");
        return;
    }
    if (!pm_scoop_lit(1)) {
        if (vmr_prompt_up > 0) vmr_prompt_hide("another mode of ours is lit at the scoop");
        return;
    }
    vmr_began = vmr_lit_at;               /* the cue's pattern from when it was lit */
    vmr_prompt_show();
}

/* The cabinet's buttons for one step (the first step of a tick also counts a tap that came and went inside it). */
static uint32_t vmr_buttons(int first)
{
    const struct pm_input *in = pm_input();
    uint32_t v = 0;
    if (in->b[PM_BTN_LEFT].down || (first && in->b[PM_BTN_LEFT].pressed)) v |= VM_IN_LEFT;
    if (in->b[PM_BTN_RIGHT].down || (first && in->b[PM_BTN_RIGHT].pressed)) v |= VM_IN_RIGHT;
    if (in->b[vmr_act].down || (first && in->b[vmr_act].pressed)) v |= VM_IN_ACTION;
    return v;
}

/* The clip the engine is waiting on: has it ended? (live play: the machine's clip; no file: the card's time) */
static uint32_t vmr_clip_bit(void)
{
    if (vmr_clip < 0) return 0;
    if (!vmr_clip_ours) return vmr_e.step_no - vmr_clip_step >= VMR_NO_FILE_CLIP_STEPS ? VM_IN_CLIP_DONE : 0;
    if (pm_clip_taken() != vmr_clip_taken) {   /* PAD-1835: the game's own clip took the one surface */
        unsigned long in = pm_ms() - vmr_clip_ms;
        const char *cue = vmr_clip < VM_NCLIPS ? VM_CLIP_CUES[vmr_clip] : "";
        vmr_clip_taken = pm_clip_taken();
        if (!vmr_clip_again && in < VMR_CLIP_AGAIN_MS && cue[0]) {
            vmr_clip_again = 1;
            pm_log("vm %s: clip %d was taken by the game's own clip %lu ms in - played again at once", VM_FOLDER,
                   vmr_clip, in);
            vmr_clip_ours = pa_clip_full(&vmr_own, cue);
            vmr_clip_seen = 0; vmr_clip_ms = pm_ms(); vmr_clip_taken = pm_clip_taken();
            return 0;
        }
        pm_log("vm %s: clip %d was taken by the game's own clip %lu ms in%s - taken as ended", VM_FOLDER, vmr_clip, in,
               vmr_clip_again ? ", after it was played again" : "");
        return VM_IN_CLIP_DONE;
    }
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
            vmr_clip_taken = pm_clip_taken(); vmr_clip_again = 0;   /* PAD-1835 */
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
    vmr_hud_tick();                       /* PAD-1801: the mode's HUD object, up only while it waits */
    if (now - vmr_last_check >= 250) {
        vmr_last_check = now;
        if (!vmr_on && pm_trigger(VM_FOLDER ".start")) vmr_start("Start mode now", 1, 0);
        if (vmr_on && pm_trigger(VM_FOLDER ".stop")) { vmr_finish("stopped by its stop file"); return; }
    }
    {                                     /* PAD-1668: a new game: no plays yet for the levels */
        int g = pm_in_game();
        if (g && !vmr_was_in_game) {
            int p;
            for (p = 0; p < 5; p++) vmr_plays[p] = 0;
            vmr_plays_all = 0;
            vmr_unlight("a new game");        /* PAD-1801: what was lit was the last game's */
        }
        vmr_was_in_game = g;
    }
    if (!vmr_on && VMR_LINK.ask != VMR_LINK.answered && VMR_LINK.ask != vmr_ask_no) {   /* PAD-1668: a mode asks */
        vmr_ask_no = VMR_LINK.ask;
        pm_log("vm %s: asked for by a mode of ours (x%d in)", VM_FOLDER, (int)VMR_LINK.ask_mult);
        if (!vmr_start("asked for by a mode", VMR_LINK.ask_mult, 1)) {
            vm_pays_begin(&vmr_py, &vmr_pt, 1, 0, vmr_e.doc.sps);   /* nothing played: every number 0 */
            vmr_asked = 1;
            vmr_answer(0);
            vmr_asked = 0;
        }
    }
    if (!vmr_on) {
        int p, lit = 0;
        for (p = 0; p < 5; p++) lit |= vmr_lit_mult[p] != 0;
        if (lit) vmr_lit_tick();
        return;
    }
    /* ended from outside: the game's end (and the service menu, which ends it), the ball's end, a tilt or slam, the
     * screen game's cap, or the game taking it back */
    if (!pm_running()) { vmr_finish("the game ended the mode"); return; }
    if (!pm_in_game()) { vmr_finish("the game is over"); return; }
    if (pm_service_presses() != vmr_svc0) { vmr_finish("the service menu was opened"); return; }
    if (vmr_waiting) {                    /* PAD-1785: the ball first */
        vmr_save_renew(pm_ms());
        if (!vmr_try_go()) { vmr_prompt_show(); return; }
    }
    if (vmr_sg_bits && !pm_screen_game_on()) { vmr_finish("the game took its wait back (a tilt, the ball's end or the cap)"); return; }
    if (vmr_total_at) {                   /* PAD-1835: its total on its last frame, then the game has its screen back */
        now = pm_ms();
        vmr_save_renew(now);
        if (now - vmr_total_at >= VMR_TOTAL_MS) { vmr_finish(vmr_total_why); return; }
        vmr_total_draw(now);
        return;
    }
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
        vm_pays_step(&vmr_py, &vmr_pt, &vmr_e);     /* PAD-1668: what this step earned */
        vmr_steps++; vmr_stat_steps++;
        vm_sound_cues(&vmr_snd, &vmr_e, vmr_e.step_no - 1);
        vmr_events();
    }
    vmr_pay_points();
    vmr_save_renew(now);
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
    if (!more) {
        vmr_total_why = vmr_e.outcome == 1 ? "won" : "lost";
        if (!vmr_prompt_font) {          /* PAD-1835: a card built before the total had its words */
            pm_log("vm %s: no total on the glass - its picture set has no font for it (write the card again)", VM_FOLDER);
            vmr_finish(vmr_total_why);
            return;
        }
        vmr_total_at = pm_ms() ? pm_ms() : 1;
        if (vmr_clip_ours && pm_clip_playing()) pm_clip_stop();   /* its last frame, not a clip, under the total */
        pm_log("vm %s: the play is over (%s): its total, %lld points, stays on its last frame for %lu ms", VM_FOLDER,
               vmr_total_why, (long long)vmr_py.points, VMR_TOTAL_MS);
        vmr_total_draw(vmr_total_at);
        return;
    }
    vmr_draw(vmr_clip >= 0 && vmr_clip_ours && pm_clip_playing());
}

static void vmr_init(void)
{
    int err = vm_load(&vmr_e, VM_PACK, (uint32_t)sizeof VM_PACK);
    vmr_pack_ok = !err;
    pa_load(&vmr_own);
    if (!vm_pays_load(&vmr_pt, VM_PAYS, VM_NPAYS)) {              /* PAD-1668 */
        pm_log("vm %s: its pays table did not read: it pays its score alone", VM_FOLDER);
        vm_pays_load(&vmr_pt, 0, 0);
    }
    if (!err) {
        vm_pays_keep_lengths(&vmr_e, vmr_len0);
        VMR_LINK.present = 1;
        VMR_LINK.answered = VMR_LINK.ask;   /* an ask from before this boot is not owed */
        vmr_ask_no = VMR_LINK.ask;
    }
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
