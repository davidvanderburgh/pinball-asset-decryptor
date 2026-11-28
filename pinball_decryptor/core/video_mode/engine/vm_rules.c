/* vm_rules.c - rule cards (PAD-1665): when this happens, then do that.
 *
 * Included by vm_engine.c (it is part of the engine, under the same rules: no malloc, no floats, no stdio). A
 * phase's cards are played in one pass a play step, after the things have moved and before they collide:
 *
 *   1. timers count down; a timer that reaches 0 has ended this step;
 *   2. every card whose event happened is queued with what it happened to (the two things that started to touch,
 *      where a thing left the screen), at most VM_MAX_FIRES runs a step (more are dropped and counted);
 *   3. the values are noted as this pass saw them: a crossing is between two passes, so a card that changes a value
 *      is seen crossing by the next step's pass, never this one's (a card can never run itself within a step);
 *   4. the queued runs do their then-steps in card order.
 *
 * So a step's work has a ceiling whatever the cards say, and the same cards, seed and buttons play the same on
 * every machine. rules.py's loops() is the budget check that tells a maker their cards would spawn without end.
 */

typedef struct { int32_t r, a, b, sa, sb, ax, ay, bx, by; } vm_fire;   /* a card run: its things, their serials, places */
static vm_fire fq[VM_MAX_FIRES];
static int32_t nfq;
static vm_step_hook g_hook;
static void *g_hook_user;

void vm_set_step_hook(vm_step_hook fn, void *user) { g_hook = fn; g_hook_user = user; }

static int32_t timer_value(int32_t steps) { return (int32_t)(((int64_t)steps * ONE) / 60); }
static int32_t timer_steps(int32_t v) { return v <= 0 ? 0 : (int32_t)(((int64_t)v * 60 + ONE / 2) >> 16); }

/* a value set by a card or the hook: kept inside its range; a timer set to more than 0 runs from it */
static void value_put(vm_engine *e, int32_t i, int32_t v)
{
    const vm_value *d = &e->doc.value[i];
    v = clampi(v, d->min, d->max);
    if (d->type == VM_VAL_TIMER) {
        e->tsteps[i] = timer_steps(v);
        v = clampi(timer_value(e->tsteps[i]), d->min, d->max);
    }
    e->values[i] = v;
}

/* the phase's start: timers from their start, nothing held or mashed, nothing gone */
static void rules_begin(vm_engine *e)
{
    int32_t i;
    for (i = 0; i < e->doc.nvalue; i++) {
        if (e->doc.value[i].type == VM_VAL_TIMER) value_put(e, i, e->doc.value[i].start);
        e->vprev[i] = e->values[i];
    }
    for (i = 0; i < VM_MAX_RULES; i++) e->rule_t[i] = e->rule_w[i] = 0;
    e->left_n = 0;
    for (i = 0; i < (VM_MAX_KINDS + 31) / 32; i++) e->leave_kinds[i] = 0;
    {
        const vm_phase *p = &e->doc.phase[e->phase];
        for (i = p->rule0; i < p->rule0 + p->nrule; i++)
            if (e->doc.rule[i].event == VM_RE_LEAVES) e->leave_kinds[e->doc.rule[i].a >> 5] |= 1u << (e->doc.rule[i].a & 31);
    }
}

/* a thing a leaves_screen card watches has left once its picture is wholly off the stage on a side it is moving
 * towards (one spawned above the stage and falling has not); others go only past the engine's margin, as before */
static int left_view(const vm_engine *e, const vm_thing *t, int32_t ox, int32_t oy)
{
    const vm_picture *p = &e->doc.pic[e->doc.kind[t->kind].picture];
    int32_t sc = vm_fxmul(t->scale < 0 ? -t->scale : t->scale, p->texel);
    int32_t w = p->w * sc, h = p->h * sc;
    int32_t x0 = t->x - vm_fxmul(p->ax, w), y0 = t->y - vm_fxmul(p->ay, h);
    if (!((e->leave_kinds[t->kind >> 5] >> (t->kind & 31)) & 1)) return 0;
    return (x0 + w < 0 && t->x < ox) || (x0 > DEG(e->doc.stage_w) && t->x > ox)
        || (y0 + h < 0 && t->y < oy) || (y0 > DEG(e->doc.stage_h) && t->y > oy);
}

/* a thing gone off the stage this step, for leaves_screen cards */
static void gone(vm_engine *e, const vm_thing *t)
{
    if (e->left_n >= VM_MAX_LEFT) return;
    e->left[e->left_n][0] = t->kind; e->left[e->left_n][1] = t->x; e->left[e->left_n][2] = t->y;
    e->left_n++;
}

static void fire_card(vm_engine *e, int32_t r, int32_t a, int32_t b, int32_t x, int32_t y)
{
    vm_fire *f;
    if (nfq >= VM_MAX_FIRES) { e->rules_dropped++; return; }
    f = &fq[nfq++];
    f->r = r; f->a = a; f->b = b;
    f->sa = a >= 0 ? e->th[a].serial : -1; f->sb = b >= 0 ? e->th[b].serial : -1;
    f->ax = a >= 0 ? e->th[a].x : x; f->ay = a >= 0 ? e->th[a].y : y;
    f->bx = b >= 0 ? e->th[b].x : x; f->by = b >= 0 ? e->th[b].y : y;
}

/* the thing a step works on, if it is still the one the card saw (a slot freed and taken again is not) */
static int32_t subject(const vm_engine *e, const vm_fire *f, int32_t on)
{
    int32_t s = on == VM_RO_A ? f->a : on == VM_RO_B ? f->b : -1;
    int32_t ser = on == VM_RO_A ? f->sa : f->sb;
    return s >= 0 && e->th[s].alive && e->th[s].serial == ser ? s : -1;
}

static void on_thing(vm_engine *e, const vm_act *a, int32_t s)
{
    vm_thing *t = &e->th[s];
    switch (a->op) {
    case VM_RA_REMOVE:
        if (t->role == VM_ROLE_NONE) t->alive = 0;   /* the player, a boss or a sight stays: the kind needs it */
        break;
    case VM_RA_MOVE:
        t->x = clampi(t->x + a->x, 0, DEG(e->doc.stage_w));
        t->y = clampi(t->y + a->y, 0, DEG(e->doc.stage_h));
        break;
    case VM_RA_ANIMATE:
        t->anim = a->extra; t->anim_t = t->age;
        break;
    default: break;
    }
}

/* one then-step; 1 when it moved the play to another card (nothing more of this step is played) */
static int act(vm_engine *e, const vm_act *a, const vm_fire *f)
{
    int32_t s, n;
    switch (a->op) {
    case VM_RA_ADD_HEALTH:
        if (e->health_max <= 0 || !a->value) break;
        if (a->value < 0 && e->health > 0) {
            int32_t x = DEG(e->doc.stage_w / 2), y = DEG(e->doc.stage_h / 2);
            e->health = clampi(e->health + a->value, 0, e->health_max); e->flawless = 0;
            if (e->player >= 0) { e->th[e->player].squash = SQUASH_STEPS; x = e->th[e->player].x; y = e->th[e->player].y; }
            emit(e, VM_EV_HURT, e->health, 0, 0);
            shake(e, 6);
            happen(e, VM_ON_HURT, VM_BURST_HURT, x, y, e->health, e->player >= 0);
        } else if (a->value > 0) e->health = clampi(e->health + a->value, 0, e->health_max);
        break;
    case VM_RA_SCORE:
        if (a->value > 0) add_score(e, a->value);
        else if (a->value < 0) {
            e->score = e->score + a->value > 0 ? e->score + a->value : 0;
            e->phase_score = e->phase_score + a->value > 0 ? e->phase_score + a->value : 0;
        }
        break;
    case VM_RA_SPAWN: {
        int32_t x = a->x, y = a->y;
        if (a->on == VM_AT_A) { x = f->ax; y = f->ay; }
        else if (a->on == VM_AT_B) { x = f->bx; y = f->by; }
        for (n = 0; n < a->value; n++) {
            int32_t xx = x;
            if (a->spread > 0) { if (xx == NONE) xx = DEG(e->doc.stage_w / 2); xx += rnd_range(e, -a->spread, a->spread); }
            spawn(e, a->target, xx, y, -1);
        }
        break;
    }
    case VM_RA_REMOVE: case VM_RA_MOVE: case VM_RA_ANIMATE:
        if (a->on == VM_RO_ALL) {
            for (s = 0; s < VM_MAX_THINGS; s++) if (e->th[s].alive && e->th[s].kind == a->target) on_thing(e, a, s);
        } else if ((s = subject(e, f, a->on)) >= 0) on_thing(e, a, s);
        break;
    case VM_RA_SOUND: if (a->target >= 0) sound(e, a->target, VM_SND_PLAY, 0, 0); break;
    case VM_RA_SHAKE: shake(e, a->value); break;
    case VM_RA_FLASH: flash(e, (uint32_t)a->extra, a->value); break;
    case VM_RA_CHANGE_VALUE: value_put(e, a->target, e->values[a->target] + a->value); break;
    case VM_RA_SET_VALUE: value_put(e, a->target, a->value); break;
    case VM_RA_GO_TO: go_card(e, a->target); return 1;
    case VM_RA_WIN: e->kind_won = 1; break;
    case VM_RA_LOSE: e->kind_lost = 1; break;
    default: break;
    }
    return 0;
}

/* the touch cards: each pair of their things that overlaps now and did not last step runs the card once */
static void touches(vm_engine *e, const vm_phase *p)
{
    static uint32_t na[VM_MAX_THINGS], nb[VM_MAX_THINGS];
    int32_t r, i, j, ti = 0;
    int any = 0;
    vm_hitbox ha, hb;
    for (r = p->rule0; r < p->rule0 + p->nrule; r++) if (e->doc.rule[r].event == VM_RE_TOUCH) any = 1;
    if (!any) return;
    for (i = 0; i < VM_MAX_THINGS; i++) na[i] = nb[i] = 0;
    for (r = p->rule0; r < p->rule0 + p->nrule && ti < VM_MAX_TOUCH; r++) {
        const vm_rule *u = &e->doc.rule[r];
        uint32_t bit;
        if (u->event != VM_RE_TOUCH) continue;
        bit = 1u << ti++;
        for (i = 0; i < VM_MAX_THINGS; i++) {
            vm_thing *x = &e->th[i];
            if (!x->alive || x->hidden || x->kind != u->a) continue;
            hitbox(e, x, &ha);
            for (j = u->a == u->b ? i + 1 : 0; j < VM_MAX_THINGS; j++) {
                vm_thing *y = &e->th[j];
                if (j == i || !y->alive || y->hidden || y->kind != u->b) continue;
                hitbox(e, y, &hb);
                if (!overlap(&ha, &hb)) continue;
                na[i] |= bit; nb[j] |= bit;
                if (!((x->touch_a & bit) && (y->touch_b & bit))) fire_card(e, r, i, j, 0, 0);
            }
        }
    }
    for (i = 0; i < VM_MAX_THINGS; i++) { e->th[i].touch_a = na[i]; e->th[i].touch_b = nb[i]; }
}

/* the phase's cards for this play step; 1 when a card moved the play to another card */
static int rules(vm_engine *e)
{
    const vm_phase *p = &e->doc.phase[e->phase];
    uint64_t ended = 0;
    int32_t i, r;
    for (i = 0; i < e->doc.nvalue; i++)
        if (e->doc.value[i].type == VM_VAL_TIMER && e->tsteps[i] > 0) {
            e->tsteps[i]--;
            e->values[i] = clampi(timer_value(e->tsteps[i]), e->doc.value[i].min, e->doc.value[i].max);
            if (!e->tsteps[i]) ended |= 1ull << i;
        }
    nfq = 0;
    for (r = p->rule0; r < p->rule0 + p->nrule; r++) {
        const vm_rule *u = &e->doc.rule[r];
        uint32_t bit = u->button >= 0 ? 1u << u->button : 0;
        switch (u->event) {
        case VM_RE_PHASE_STARTS: if (e->t == 1) fire_card(e, r, -1, -1, NONE, NONE); break;
        case VM_RE_PRESSED: if (e->pressed & bit) fire_card(e, r, -1, -1, NONE, NONE); break;
        case VM_RE_RELEASED: if (e->released & bit) fire_card(e, r, -1, -1, NONE, NONE); break;
        case VM_RE_HELD:
            if (e->in & bit) {
                e->rule_t[r]++;
                if (u->value <= 0 || e->rule_t[r] == u->value) fire_card(e, r, -1, -1, NONE, NONE);
            } else e->rule_t[r] = 0;
            break;
        case VM_RE_MASHED:
            if (e->pressed & bit) {
                if (e->rule_t[r] == 0 || e->t - e->rule_w[r] >= 60) { e->rule_t[r] = 1; e->rule_w[r] = e->t; }
                else e->rule_t[r]++;
                if (e->rule_t[r] >= u->value) { fire_card(e, r, -1, -1, NONE, NONE); e->rule_t[r] = 0; }
            }
            break;
        case VM_RE_TIMER_ENDS: if ((ended >> u->a) & 1) fire_card(e, r, -1, -1, NONE, NONE); break;
        case VM_RE_VALUE_CROSSES: {
            int32_t was = e->vprev[u->a], now = e->values[u->a];
            if (u->dir == 0 ? (was < u->value && now >= u->value) : (was > u->value && now <= u->value))
                fire_card(e, r, -1, -1, NONE, NONE);
            break;
        }
        case VM_RE_LEAVES:
            for (i = 0; i < e->left_n; i++)
                if (e->left[i][0] == u->a) fire_card(e, r, -1, -1, e->left[i][1], e->left[i][2]);
            break;
        default: break;
        }
    }
    touches(e, p);
    for (i = 0; i < e->doc.nvalue; i++) e->vprev[i] = e->values[i];
    for (i = 0; i < nfq; i++) {
        const vm_rule *u = &e->doc.rule[fq[i].r];
        int32_t j;
        e->rules_fired++;
        for (j = 0; j < u->nact; j++) if (act(e, &e->doc.act[u->act0 + j], &fq[i])) return 1;
    }
    if (p->kind == VM_K_CUSTOM && g_hook) g_hook(e, e->phase, g_hook_user);
    return 0;
}

static int check_rules(const vm_doc *d)
{
    int32_t i;
    for (i = 0; i < d->nphase; i++) if (!SPAN(d->phase[i].rule0, d->phase[i].nrule, d->nrule)) return 1;
    for (i = 0; i < d->nrule; i++) {
        const vm_rule *u = &d->rule[i];
        if (!RANGE(u->event, VM_RE_TOUCH, VM_RE_PHASE_STARTS) || !RANGE(u->button, -1, 2) || !RANGE(u->dir, 0, 1)
            || !SPAN(u->act0, u->nact, d->nact)) return 1;
        switch (u->event) {
        case VM_RE_TOUCH: if (!IDX(u->a, d->nkind) || !IDX(u->b, d->nkind)) return 1; break;
        case VM_RE_LEAVES: if (!IDX(u->a, d->nkind)) return 1; break;
        case VM_RE_VALUE_CROSSES: if (!IDX(u->a, d->nvalue)) return 1; break;
        case VM_RE_TIMER_ENDS: if (!IDX(u->a, d->nvalue) || d->value[u->a].type != VM_VAL_TIMER) return 1; break;
        case VM_RE_PRESSED: case VM_RE_RELEASED: if (u->button < 0) return 1; break;
        case VM_RE_HELD: if (u->button < 0 || !RANGE(u->value, 0, 36000)) return 1; break;
        case VM_RE_MASHED: if (u->button < 0 || !RANGE(u->value, 2, 99)) return 1; break;
        default: break;
        }
    }
    for (i = 0; i < d->nact; i++) {
        const vm_act *a = &d->act[i];
        switch (a->op) {
        case VM_RA_SPAWN:
            if (!IDX(a->target, d->nkind) || !RANGE(a->on, VM_AT_A, VM_AT_XY) || !RANGE(a->value, 1, VM_SPAWN_MAX)
                || !RANGE(a->spread, 0, FAR)) return 1;
            if ((a->x != NONE && !RANGE(a->x, -FAR, FAR)) || (a->y != NONE && !RANGE(a->y, -FAR, FAR))) return 1;
            break;
        case VM_RA_REMOVE: case VM_RA_MOVE: case VM_RA_ANIMATE:
            if (!RANGE(a->on, VM_RO_A, VM_RO_ALL) || (a->on == VM_RO_ALL && !IDX(a->target, d->nkind))) return 1;
            if (a->op == VM_RA_MOVE && (!RANGE(a->x, -FAR, FAR) || !RANGE(a->y, -FAR, FAR))) return 1;
            if (a->op == VM_RA_ANIMATE && !IDX(a->extra, d->nanim)) return 1;
            break;
        case VM_RA_CHANGE_VALUE: case VM_RA_SET_VALUE: if (!IDX(a->target, d->nvalue)) return 1; break;
        case VM_RA_SOUND: if (!OPT(a->target, d->nsounds)) return 1; break;
        case VM_RA_GO_TO: if (!IDX(a->target, d->ncard) || d->card[a->target].type != VM_CARD_PHASE) return 1; break;
        case VM_RA_SHAKE: if (!RANGE(a->value, 0, 64)) return 1; break;
        case VM_RA_FLASH: if (!RANGE(a->value, 0, 255)) return 1; break;
        case VM_RA_ADD_HEALTH: if (!RANGE(a->value, -99, 99)) return 1; break;
        case VM_RA_SCORE: if (!RANGE(a->value, -100000000, 100000000)) return 1; break;
        case VM_RA_WIN: case VM_RA_LOSE: break;
        default: return 1;
        }
    }
    return 0;
}

/* ---- the C SDK's own step (vm_engine.h) ---- */
int32_t vm_spawn_thing(vm_engine *e, int32_t kind, int32_t x, int32_t y)
{
    return IDX(kind, e->doc.nkind) ? spawn(e, kind, x, y, -1) : -1;
}
void vm_remove_thing(vm_engine *e, int32_t slot)
{
    if (IDX(slot, VM_MAX_THINGS) && e->th[slot].alive && e->th[slot].role == VM_ROLE_NONE) e->th[slot].alive = 0;
}
void vm_add_points(vm_engine *e, int32_t n) { add_score(e, n); }
void vm_set_value(vm_engine *e, int32_t value, int32_t v) { if (IDX(value, e->doc.nvalue)) value_put(e, value, v); }
void vm_end_phase(vm_engine *e, int won) { if (won) e->kind_won = 1; else e->kind_lost = 1; }
int vm_button_held(const vm_engine *e, int32_t btn) { return RANGE(btn, 0, 2) && (e->in & (1u << btn)) != 0; }
int vm_button_pressed(const vm_engine *e, int32_t btn) { return RANGE(btn, 0, 2) && (e->pressed & (1u << btn)) != 0; }
