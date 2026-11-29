/* vm_pays.h - what a video mode pays into the pinball game (PAD-1668).
 *
 * The document's `pays` is compiled (core/video_mode/pays.py) into a table of 32-bit words apart from the engine's
 * pack, so the pack and its hashes are what they were. This header reads the table and, after each engine step, the
 * step's events, and keeps what the play has earned: the pinball points, add-a-balls, extra balls, jackpots lit,
 * multiplier steps and saved values, and the numbers the pinball side reads back (won, phases won and lost, score,
 * kills, pickups, best combo). It is the one calculator: the machine's runtime (vm_runtime.h), the app's WebAssembly
 * (vm_wasm.c) and vmrun include it, so the app's player shows what the machine pays for the same buttons.
 *
 * The table (little end first):
 *   0 magic "VPY1"   1 version   2 flags (1 = multiplier_in)   3,4 start_score   5,6 floor (lo, hi)
 *   7 score_scale x 1000   8 pay_step_pct x 100   9 the awards' count, then VM_PAY_WORDS words each:
 *   when, phase, at, award, amount lo, amount hi, of (a thing kind), per, name (a saved value's index), 0
 *
 * Nothing here allocates or calls the C library (the mode rules). */
#ifndef VM_PAYS_H
#define VM_PAYS_H

#include "vm_engine.h"

#define VM_PAYS_MAGIC   0x31595056u   /* "VPY1" */
#define VM_PAYS_VERSION 1
#define VM_PAYS_HEAD    10
#define VM_PAY_WORDS    10
#define VM_PAYS_MAX     16            /* the schema's maxItems */
#define VM_PAYS_NAMES   16            /* saved values one mode may set */

enum { VM_PW_WON, VM_PW_LOST, VM_PW_PHASE_WON, VM_PW_EACH_KILL, VM_PW_PICKUPS_REACH, VM_PW_START, VM_PW_FLAWLESS,
       VM_PW_COLLECTED };   /* flawless: won with no hit taken */
enum { VM_PA_SCORE, VM_PA_ADD_A_BALL, VM_PA_EXTRA_BALL, VM_PA_LIGHT_JACKPOT, VM_PA_MULTIPLIER, VM_PA_SAVED_VALUE };
/* per: 0 none, 1 time left (s), 2 health left, 3 ammo left, VM_PER_VALUE + i: the value i */
enum { VM_PER_NONE, VM_PER_TIME_LEFT, VM_PER_HEALTH_LEFT, VM_PER_AMMO_LEFT, VM_PER_VALUE };

typedef struct { int32_t when, phase, at, award; int64_t amount; int32_t of, per, name; } vm_pay_award;
typedef struct {
    int32_t ok, mult_in, scale_milli, step_bp, naward;
    int64_t start_score, floor;
    vm_pay_award aw[VM_PAYS_MAX];
} vm_pay_table;

typedef struct {
    /* what it pays */
    int64_t points;                  /* pinball points earned so far (the host pays the change) */
    int32_t add_a_balls, extra_balls, jackpots, multiplier;
    int64_t saved[VM_PAYS_NAMES];
    uint32_t saved_set;              /* a bit for each saved value an award set */
    /* what happened, for the pinball side */
    int32_t outcome;                 /* -1 playing, 0 lost, 1 won */
    int32_t finished, flawless, video_score, kills, pickups, best_combo;
    int32_t phases_won, phases_lost; /* phases won; phases lost for good (a try left is not lost) */
    uint32_t won_mask, lost_mask;    /* which (a bit a phase, the first 32) */
    /* the play's own */
    int32_t mult, level, left_steps, sps;
    uint32_t once;                   /* a pickups_reach award paid */
} vm_pays;

static int32_t vm_pays_word(const int32_t *w, uint32_t n, uint32_t i) { return i < n ? w[i] : 0; }
static int64_t vm_pays_u64(const int32_t *w, uint32_t n, uint32_t i)
{
    return (int64_t)(((uint64_t)(uint32_t)vm_pays_word(w, n, i + 1) << 32) | (uint32_t)vm_pays_word(w, n, i));
}

/* 1 = a table it understands (none at all, n == 0, is a mode that pays nothing: also 1) */
static int vm_pays_load(vm_pay_table *t, const int32_t *w, uint32_t n)
{
    uint32_t i, k;
    vm_pay_table z = { 0 };
    *t = z;
    t->scale_milli = 1000;
    if (!n) { t->ok = 1; return 1; }
    if (n < VM_PAYS_HEAD || (uint32_t)w[0] != VM_PAYS_MAGIC || w[1] != VM_PAYS_VERSION) return 0;
    t->mult_in = w[2] & 1;
    t->start_score = vm_pays_u64(w, n, 3);
    t->floor = vm_pays_u64(w, n, 5);
    t->scale_milli = w[7] < 0 ? 0 : w[7];
    t->step_bp = w[8] < 0 ? 0 : w[8];
    t->naward = w[9] < 0 ? 0 : w[9] > VM_PAYS_MAX ? VM_PAYS_MAX : w[9];
    if (n < VM_PAYS_HEAD + (uint32_t)t->naward * VM_PAY_WORDS) return 0;
    for (k = 0; k < (uint32_t)t->naward; k++) {
        vm_pay_award *a = &t->aw[k];
        i = VM_PAYS_HEAD + k * VM_PAY_WORDS;
        a->when = w[i]; a->phase = w[i + 1]; a->at = w[i + 2]; a->award = w[i + 3];
        a->amount = vm_pays_u64(w, n, i + 4);
        a->of = w[i + 6]; a->per = w[i + 7]; a->name = w[i + 8];
        if (a->name < 0 || a->name >= VM_PAYS_NAMES) a->name = 0;
    }
    t->ok = 1;
    return 1;
}

/* the amount scaled by the level played (pay_step_pct a level) */
static int64_t vm_pays_lvl(const vm_pays *p, const vm_pay_table *t, int64_t v)
{
    return p->level > 0 && t->step_bp ? v * (10000 + (int64_t)t->step_bp * p->level) / 10000 : v;
}

/* points: the multiplier passed in (when the mode takes one), then the level */
static void vm_pays_points(vm_pays *p, const vm_pay_table *t, int64_t v)
{
    if (t->mult_in && p->mult > 1) v *= p->mult;
    p->points += vm_pays_lvl(p, t, v);
}

static int64_t vm_pays_per(const vm_pays *p, const vm_engine *e, const vm_pay_award *a, int32_t steps_left,
                           int32_t health)
{
    if (a->per == VM_PER_NONE) return 1;
    if (a->per == VM_PER_TIME_LEFT) return p->sps ? steps_left / p->sps : 0;
    if (a->per == VM_PER_HEALTH_LEFT) return health;
    if (a->per == VM_PER_AMMO_LEFT) return e ? e->ammo : 0;
    if (a->per >= VM_PER_VALUE && a->per - VM_PER_VALUE < VM_MAX_VALUES && e)
        return e->values[a->per - VM_PER_VALUE] >> 16;
    return 0;
}

static void vm_pays_give(vm_pays *p, const vm_pay_table *t, const vm_pay_award *a, int64_t times)
{
    int64_t n = a->amount * times;
    if (n <= 0) return;
    switch (a->award) {
    case VM_PA_SCORE: vm_pays_points(p, t, n); break;
    case VM_PA_ADD_A_BALL: p->add_a_balls += (int32_t)n; break;
    case VM_PA_EXTRA_BALL: p->extra_balls += (int32_t)n; break;
    case VM_PA_LIGHT_JACKPOT: p->jackpots += (int32_t)n; break;
    case VM_PA_MULTIPLIER: p->multiplier += (int32_t)n; break;
    case VM_PA_SAVED_VALUE: p->saved[a->name] = n; p->saved_set |= 1u << a->name; break;
    default: break;
    }
}

/* the awards of one `when` (and its match), each paid `per` what is left */
static void vm_pays_when(vm_pays *p, const vm_pay_table *t, const vm_engine *e, int32_t when, int32_t match,
                         int32_t steps_left, int32_t health)
{
    int32_t k;
    for (k = 0; k < t->naward; k++) {
        const vm_pay_award *a = &t->aw[k];
        if (a->when != when) continue;
        if ((when == VM_PW_PHASE_WON && a->phase != match) || (when == VM_PW_COLLECTED && a->of != match)) continue;
        if (when == VM_PW_PICKUPS_REACH) {
            if ((p->once >> k) & 1u || match < a->at) continue;
            p->once |= 1u << k;
        }
        vm_pays_give(p, t, a, vm_pays_per(p, e, a, steps_left, health));
    }
}

/* a play begins: `mult` the multiplier earned before it (1 none), `level` as vm_start's; pays its start */
static void vm_pays_begin(vm_pays *p, const vm_pay_table *t, int32_t mult, int32_t level, int32_t sps)
{
    vm_pays z = { 0 };
    *p = z;
    p->outcome = -1;
    p->flawless = 1;
    p->mult = mult < 1 ? 1 : mult;
    p->level = level < 0 ? 0 : level;
    p->sps = sps > 0 ? sps : 60;
    if (!t->ok) return;
    if (t->start_score > 0) vm_pays_points(p, t, t->start_score);
    vm_pays_when(p, t, 0, VM_PW_START, 0, 0, 0);
}

/* after each vm_step: the step's events */
static void vm_pays_step(vm_pays *p, const vm_pay_table *t, const vm_engine *e)
{
    int32_t j;
    if (e->combo > p->best_combo) p->best_combo = e->combo;
    for (j = 0; j < e->nevents; j++) {
        const vm_event *ev = &e->events[j];
        switch (ev->type) {
        case VM_EV_SCORE:
            p->video_score = ev->b;
            if (t->ok && ev->a > 0) vm_pays_points(p, t, (int64_t)ev->a * t->scale_milli / 1000);
            break;
        case VM_EV_KILL:
            p->kills++;
            if (t->ok) vm_pays_when(p, t, e, VM_PW_EACH_KILL, 0, p->left_steps, e->health);
            break;
        case VM_EV_PICKUP:
            p->pickups++;
            if (t->ok) {
                vm_pays_when(p, t, e, VM_PW_COLLECTED, ev->a, p->left_steps, e->health);
                vm_pays_when(p, t, e, VM_PW_PICKUPS_REACH, p->pickups, p->left_steps, e->health);
            }
            break;
        case VM_EV_HURT:
            p->flawless = 0;
            break;
        case VM_EV_PHASE_WON:
            p->phases_won++;
            if (ev->a >= 0 && ev->a < 32) p->won_mask |= 1u << ev->a;
            p->left_steps = ev->b;
            if (t->ok) vm_pays_when(p, t, e, VM_PW_PHASE_WON, ev->a, ev->b, ev->c);
            break;
        case VM_EV_PHASE_LOST:
            if (ev->b <= 0) {        /* no try left: lost for good */
                p->phases_lost++;
                if (ev->a >= 0 && ev->a < 32) p->lost_mask |= 1u << ev->a;
            }
            break;
        case VM_EV_FINISHED:
            p->finished = 1;
            p->outcome = ev->a ? 1 : 0;
            p->video_score = ev->b;
            p->flawless = ev->c ? 1 : 0;
            if (t->ok) {
                vm_pays_when(p, t, e, ev->a ? VM_PW_WON : VM_PW_LOST, 0, p->left_steps, e->health);
                if (ev->c && ev->a) vm_pays_when(p, t, e, VM_PW_FLAWLESS, 0, p->left_steps, e->health);
                if (p->points < t->floor) p->points = t->floor;
            }
            break;
        default:
            break;
        }
    }
}

/* the operator's length (PAD-1668): every phase's clock scaled to pct of the document's, from the lengths kept at load
 * (`orig`, VM_MAX_PHASES of them: fill it once with vm_pays_keep_lengths). 100 = as made. */
static void vm_pays_keep_lengths(const vm_engine *e, int32_t *orig)
{
    int32_t i;
    for (i = 0; i < e->doc.nphase && i < VM_MAX_PHASES; i++) orig[i] = e->doc.phase[i].length;
}
static void vm_pays_lengths(vm_engine *e, const int32_t *orig, int32_t pct)
{
    int32_t i;
    if (pct < 1) pct = 1;
    for (i = 0; i < e->doc.nphase && i < VM_MAX_PHASES; i++)
        e->doc.phase[i].length = orig[i] > 0 ? (int32_t)(((int64_t)orig[i] * pct + 50) / 100) : orig[i];
}

#endif
