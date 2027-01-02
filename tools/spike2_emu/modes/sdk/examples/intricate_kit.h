/* intricate_kit.h - small helpers the INTRICATE example modes share (item 152).
 *
 * Each example mode (ghidorah_heads.c, oxygen_destroyer.c, maser_barrage.c, final_wars.c,
 * anguirus_assist.c) is one .c file that includes this header. Everything here is `static`,
 * so a mode built on its own still builds, and a mode copied out of this folder takes the
 * header with it. Nothing here calls the game except through pad_mode.h, and nothing here
 * runs from a constructor (MODE_SDK.md, "The rules").
 *
 * What is in it:
 *   - kit_fresh()      a shot DEBOUNCE: the same shot inside KIT_DEBOUNCE_MS counts once. A
 *                      standup target that bounces, or a switch pressed twelve times in a
 *                      second, must never pay twelve times.
 *   - struct kit_screen  the mode's own screen: find it, hide it, a STATUS line that can
 *                      alternate between two texts, a FLASH that covers it for a moment, and
 *                      the TOTAL at the end. The words are written only when they change
 *                      (every pm_set_text leaks a small string inside the game).
 *   - kit_lights()     the port's example light sweep in any colour, sent only on a change (the
 *                      five modes no longer use it: its light set includes the inserts around the
 *                      shots, measured in item 157, so it made unlit shots look lit).
 *   - struct kit_lamps  the playfield's INSERTS the mode holds (item 157): each tick the mode says
 *                      which shots are lit and how (a colour, a pattern, a speed), and only a
 *                      change reaches the game; kit_lamps_off() hands every one back.
 *   - kit_end()        also gives up the mode's display priority (item 157); a flash on the
 *                      screen counts its time only while the screen is in view.
 *   - kit_is_tilt()    the game's tilt event: every mode ends on it, lights and all.
 *   - struct kit_timer  a countdown in ticks with the game's ten-second and 5..1 callouts.
 *   - struct kit_game  "a new game began" (player 1's score back to 0), for per-game counts.
 *   - kit_ledger       what each pack mode did this game, for FINAL WARS's qualification.
 */
#ifndef INTRICATE_KIT_H
#define INTRICATE_KIT_H

#include "pad_mode.h"

#define KIT_TICKS        60          /* ticks a second */
#define KIT_POLL         30          /* trigger files, the screen search: twice a second */
#define KIT_DEBOUNCE_MS  250         /* one shot counts once in this long */
#define KIT_WORDS        48          /* the longest line a screen is given */

#define KIT_UNUSED __attribute__((unused))

/* ---- small string helpers (no libc) --------------------------------------------------- */
static KIT_UNUSED void kit_copy(char *dst, unsigned cap, const char *src)
{
    unsigned i;
    for (i = 0; src && src[i] && i + 1 < cap; i++) dst[i] = src[i];
    dst[i] = 0;
}

static KIT_UNUSED int kit_same(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

/* "12,340,000" */
static KIT_UNUSED const char *kit_num(char *buf, unsigned cap, uint64_t v)
{
    pm_commas(buf, cap, v);
    return buf;
}

/* a value that fits a HUD counter's 200 px in the big font (hud-layers): 950,000 / 4.25M / 42.5M / 425M */
static KIT_UNUSED const char *kit_short(char *buf, unsigned cap, uint64_t v)
{
    if (v < 1000000u) return kit_num(buf, cap, v);
    if (v < 10000000u) pm_snprintf(buf, cap, "%u.%02uM", (unsigned)(v / 1000000u), (unsigned)(v % 1000000u / 10000u));
    else if (v < 100000000u) pm_snprintf(buf, cap, "%u.%uM", (unsigned)(v / 1000000u), (unsigned)(v % 1000000u / 100000u));
    else pm_snprintf(buf, cap, "%uM", (unsigned)(v / 1000000u));
    return buf;
}

/* ---- the debounce ------------------------------------------------------------------------
 * One slot per shot bit that has been seen: its last time. A shot bit seen again inside
 * KIT_DEBOUNCE_MS is not fresh. Measured motive (David, the film pack): one target hit
 * twelve times in a second paid 150,000,000 from a 30 s mode. */
#define KIT_DB_SLOTS 24
struct kit_db { uint64_t bit[KIT_DB_SLOTS]; unsigned long at[KIT_DB_SLOTS]; unsigned next; };

static KIT_UNUSED void kit_hit(uint64_t shot);    /* the lights section, below */

/* 1 if this shot (one bit, or a mask treated as one shot) counts now; it is then remembered. A hit that counts
 * while this mode runs also answers at once (kit_hit, PAD-415): every scoring shot of the pack passes here. */
static KIT_UNUSED int kit_fresh(struct kit_db *db, uint64_t bit)
{
    unsigned long now = pm_ms();
    unsigned i;
    if (!bit) return 0;
    for (i = 0; i < KIT_DB_SLOTS; i++)
        if (db->bit[i] == bit) {
            if (now - db->at[i] < KIT_DEBOUNCE_MS) {
                pm_log("%s again %lu ms after the last: counted once (debounce %d ms)",
                       pm_shot_name(bit) ? pm_shot_name(bit) : "a shot", now - db->at[i], KIT_DEBOUNCE_MS);
                return 0;
            }
            db->at[i] = now;
            if (pm_running()) kit_hit(bit);
            return 1;
        }
    i = db->next++ % KIT_DB_SLOTS;
    db->bit[i] = bit;
    db->at[i] = now;
    if (pm_running()) kit_hit(bit);
    return 1;
}

/* PAD-413: an ENDING gives way to another of our modes. A mode's words still up after it ended (its TOTAL for
 * TOTAL_SHOWN_MS, a qualification note) are dropped the tick after another mode of ours begins, whatever kind it
 * is - a pack mode's HUD would take the place anyway, a mode file's or a blocks mode's screen would not (David's
 * Premium, 2026-10-06: "on kiryu it was overlapping text at one point", BIOLLANTE beginning 4.8 s into KIRYU's 10 s
 * ending). `up`: the words are on the glass; `*begun`: pm_begun() as last seen while they were down or the mode
 * ran. 1 = drop them now. Its full-screen ending clip the runtime stops itself (pm_begin). */
static KIT_UNUSED int kit_gives_way(int up, unsigned *begun)
{
    if (!up || pm_running()) {
        *begun = pm_begun();
        return 0;
    }
    return pm_begun() != *begun;
}

/* ---- the mode's own screen -----------------------------------------------------------------
 * A screen the card build added to the HUD scene for modes/<folder>/: the node
 * PadMode_<folder>_Screen and its words PadMode_<folder>_Screen.PadMode_<folder>_Screen_Words
 * (MODE_SDK.md, "Screens"). A mode must work without it: every call here is a no-op then. */
struct kit_screen {
    const char *node_name, *text_name;
    void *node, *text;
    unsigned tries;
    int up;                                /* shown */
    char status[2][KIT_WORDS];             /* the status line, and its alternate ("" = none) */
    unsigned alt_ms;                       /* alternate every this long */
    char flash[KIT_WORDS];
    unsigned long flash_until, hide_at;    /* pm_ms() */
    char written[KIT_WORDS];               /* what the text node holds now */
    unsigned long seen;                    /* pm_ms() of the last tick (item 157: covered time) */
    unsigned begun;                        /* PAD-413: pm_begun() when its mode last ran, or it was last down */
};

static KIT_UNUSED void kit_screen_write(struct kit_screen *s, const char *words)
{
    if (kit_same(s->written, words)) return;
    kit_copy(s->written, sizeof s->written, words);
    if (s->text) pm_set_text(s->text, s->written);
}

/* The pack's screen that is up now. Every pack screen sits in the same place on the HUD, so a
 * screen coming up takes the place of the one showing (a mode's TOTAL from a moment ago). Weak and
 * shared, like the ledger below. */
__attribute__((weak, visibility("hidden"))) struct kit_screen *kit_screen_up;

static KIT_UNUSED void kit_screen_show(struct kit_screen *s, int on)
{
    if (on && kit_screen_up && kit_screen_up != s) {
        struct kit_screen *o = kit_screen_up;
        o->up = 0;
        o->hide_at = 0;
        o->flash[0] = 0;
        if (o->node) pm_show(o->node, 0);
    }
    if (on) kit_screen_up = s;
    else if (kit_screen_up == s) kit_screen_up = 0;
    s->up = on;
    s->hide_at = 0;
    if (s->node) pm_show(s->node, on);
}

/* Twice a second until found: the HUD scene can load after init. Found while the mode is
 * not using it, it is hidden at once (a built screen is visible until a mode hides it). */
static KIT_UNUSED void kit_screen_find(struct kit_screen *s)
{
    if (s->node || !pm_can(PM_CAN_SCREENS) || (s->tries++ % KIT_POLL) != 0) return;
    s->node = pm_node("hud", s->node_name);
    if (!s->node) return;
    s->text = pm_text("hud", s->text_name);
    s->written[0] = 0;
    pm_show(s->node, s->up);
    if (s->up && s->text) {
        const char *w = s->flash[0] ? s->flash : s->status[0];
        kit_copy(s->written, sizeof s->written, w);
        pm_set_text(s->text, s->written);
    }
    pm_log("screen %s found%s - %s", s->node_name, s->text ? ", with its words" : ", but NOT its words",
           s->up ? "shown, the mode is using it" : "hidden until the mode uses it");
}

/* the status line; `alt` ("" or 0 for none) alternates with it every `alt_ms` */
static KIT_UNUSED void kit_screen_status(struct kit_screen *s, const char *line, const char *alt)
{
    kit_copy(s->status[0], sizeof s->status[0], line);
    kit_copy(s->status[1], sizeof s->status[1], alt ? alt : "");
}

/* a message over the status line for `ms` */
static KIT_UNUSED void kit_screen_flash(struct kit_screen *s, unsigned ms, const char *line)
{
    kit_copy(s->flash, sizeof s->flash, line);
    s->flash_until = pm_ms() + ms;
    if (!s->up) kit_screen_show(s, 1);
    kit_screen_write(s, s->flash);
}

/* a message on a screen the mode is NOT using (qualification progress): shown for `ms`, then
 * hidden again. It is polite: while another pack screen is up (a mode running, or the total of
 * one that just ended) nothing is shown, since every screen sits in the same place. 1 = shown. */
static KIT_UNUSED int kit_screen_note(struct kit_screen *s, unsigned ms, const char *line)
{
    if (kit_screen_up && kit_screen_up != s) return 0;
    s->status[0][0] = s->status[1][0] = 0;
    kit_screen_flash(s, ms, line);
    s->hide_at = pm_ms() + ms;
    return 1;
}

/* hide the screen `ms` from now (0 = now) */
static KIT_UNUSED void kit_screen_hide_in(struct kit_screen *s, unsigned ms)
{
    if (!ms) { kit_screen_show(s, 0); return; }
    s->hide_at = pm_ms() + ms;
}

/* every tick: expire a flash, alternate the status, hide on time. While a display of the game's
 * that beat the mode's display priority covers the screen (pm_display_covered), a flash and a
 * pending hide do not use up their time: the player reads them once the screen is back. */
static KIT_UNUSED void kit_screen_tick(struct kit_screen *s)
{
    unsigned long now = pm_ms();
    if (s->up && s->seen && now > s->seen && pm_display_covered()) {
        unsigned long d = now - s->seen;
        if (s->flash[0] && s->flash_until) s->flash_until += d;
        if (s->hide_at) s->hide_at += d;
    }
    s->seen = now;
    kit_screen_find(s);
    if (kit_gives_way(s->up, &s->begun)) {
        pm_log("screen %s: another mode began - its words give way", s->node_name);
        s->flash[0] = 0;
        kit_screen_show(s, 0);
        return;
    }
    if (s->hide_at && now >= s->hide_at) {
        s->flash[0] = 0;
        kit_screen_show(s, 0);
        return;
    }
    if (!s->up) return;
    if (s->flash[0]) {
        if (now < s->flash_until) { kit_screen_write(s, s->flash); return; }
        s->flash[0] = 0;
    }
    if (s->status[1][0] && s->alt_ms && (now / s->alt_ms) % 2)
        kit_screen_write(s, s->status[1]);
    else if (s->status[0][0])
        kit_screen_write(s, s->status[0]);
}

/* ---- lights ----------------------------------------------------------------------------------
 * The port's example sweep (MODE_SDK.md, "Lights") with its colour replaced. Which lamps that
 * light set covers is not decoded (on Godzilla it is the set the game's powerline-tower award
 * uses), so a colour stands for WHAT IS LIT: each mode says which colour means which shot. A
 * command is sent only when the colour changes. */
static KIT_UNUSED int kit_token_is(const char *t, unsigned len, const char *word)
{
    unsigned i;
    for (i = 0; i < len; i++)
        if (t[i] != word[i]) return 0;
    return word[len] == 0;
}

static KIT_UNUSED int kit_recolour(char *out, unsigned cap, const char *example, unsigned r, unsigned g, unsigned b)
{
    char val[3][8];
    unsigned n = 0, found = 0;
    const char *s = example, *replace = 0;
    if (!example || cap < 2) return 0;
    pm_snprintf(val[0], sizeof val[0], "%u", r);
    pm_snprintf(val[1], sizeof val[1], "%u", g);
    pm_snprintf(val[2], sizeof val[2], "%u", b);
    while (*s) {
        const char *t;
        unsigned len, i;
        if (*s == ' ' || *s == '\t') {
            if (n + 1 >= cap) return 0;
            out[n++] = *s++;
            continue;
        }
        for (t = s, len = 0; t[len] && t[len] != ' ' && t[len] != '\t'; len++) ;
        s = t + len;
        if (replace) {
            for (i = 0; replace[i]; i++) {
                if (n + 1 >= cap) return 0;
                out[n++] = replace[i];
            }
            replace = 0;
            continue;
        }
        if (kit_token_is(t, len, "--red")) { replace = val[0]; found |= 1u; }
        else if (kit_token_is(t, len, "--green")) { replace = val[1]; found |= 2u; }
        else if (kit_token_is(t, len, "--blue")) { replace = val[2]; found |= 4u; }
        for (i = 0; i < len; i++) {
            if (n + 1 >= cap) return 0;
            out[n++] = t[i];
        }
    }
    out[n] = 0;
    return found == 7u && !replace;
}

struct kit_lights { unsigned rgb; int on; };   /* rgb = r << 16 | g << 8 | b of the sweep running */

static KIT_UNUSED void kit_lights(struct kit_lights *l, unsigned r, unsigned g, unsigned b)
{
    char cmd[200];
    unsigned rgb = (r & 255u) << 16 | (g & 255u) << 8 | (b & 255u);
    if (l->on && l->rgb == rgb) return;
    if (!kit_recolour(cmd, sizeof cmd, pm_port_text("example_lights_on"), r, g, b)) return;
    l->on = 1;
    l->rgb = rgb;
    pm_lights(cmd);
}

static KIT_UNUSED void kit_lights_off(struct kit_lights *l)
{
    const char *off = pm_port_text("example_lights_off");
    if (!l->on) return;
    l->on = 0;
    if (off) pm_lights(off);
}

/* ---- the playfield's inserts (item 157; MODE_SDK.md "Lights: named inserts") -------------------
 * The sweep above colours a light set nobody decoded. The INSERTS say exactly what is lit: the
 * lamp in front of each shot, held in a colour and a pattern while the mode wants it, over the
 * game's own light shows, while every insert the mode does not hold keeps doing what the game
 * wants (its modes, battles, multiballs around ours).
 *
 * A mode describes, every tick, what it wants lit:
 *
 *     kit_lamps_begin(&lamps);
 *     kit_lamps_shot(&lamps, collect_mask, KIT_GREEN, PM_LAMP_BLINK, 400);   the inserts of a shot
 *     kit_lamps_name(&lamps, "MASER READY", KIT_WHITE, PM_LAMP_BLINK, 150);  or of a name (list)
 *     kit_lamps_commit(&lamps);
 *
 * and the kit sends the game only a CHANGE: a group the same as last time is left alone (a blink
 * keeps its phase), a changed group is held again, and an insert no group names any more is
 * handed back at once. No insert may be in two groups of one tick. kit_lamps_off() hands back
 * every insert the mode holds: at its end, a drain, a tilt. Every mode of the pack holds its
 * inserts in ONE layer at KIT_LAMP_PRIORITY: above every light show the game ran in the measured
 * runs (1 to 145), so a lit shot of ours is never hidden by a show of the game's, and below 255,
 * where a mode file's inserts sit by default.
 *
 * How the pack speaks with lights - the game's own language, so a lit shot never looks broken (PAD-415, David after
 * a machine test: "the inserts that are lit for shots should pretty much always be flashing - when they're solid,
 * they look broken"):
 *   blink KIT_LIT_MS  lit and worth shooting, no clock on it (slower for one far off, faster as it gets close)
 *   blink faster      lit with a clock: the faster, the less time is left (kit_hurry_ms)
 *   pulse             optional: adds time, a head growing back; dim, a step of a sequence not next yet
 *   solid             done (a spike charged): never a shot still to make
 * And a hit answers: the hit shot's inserts strobe white for a moment over all of this (kit_hit). */
#define KIT_LAMP_PRIORITY 200
#define KIT_LAMP_GROUPS   8
#define KIT_LIT_MS        500      /* a lit shot's blink with no clock on it */
#define KIT_GOLD          PM_RGB(255, 170, 0)
#define KIT_ORANGE        PM_RGB(255, 80, 0)
#define KIT_GREEN         PM_RGB(0, 255, 60)
#define KIT_YELLOW        PM_RGB(255, 200, 0)
#define KIT_RED           PM_RGB(255, 0, 0)
#define KIT_WHITE         PM_RGB(255, 255, 255)
#define KIT_CYAN          PM_RGB(0, 230, 255)
#define KIT_BLUE          PM_RGB(0, 90, 255)
#define KIT_BLUE_DIM      PM_RGB(0, 30, 90)
#define KIT_PURPLE        PM_RGB(170, 0, 255)

struct kit_lamp_group { const char *names; uint64_t shots; unsigned rgb, ms; int pattern; };
struct kit_lamps {
    struct kit_lamp_group now[KIT_LAMP_GROUPS], want[KIT_LAMP_GROUPS];
    unsigned n_now, n_want;
    int prio_set;                          /* pm_lamp_priority called for this mode */
    unsigned changes;                      /* how many commits changed something (tests, logs) */
};

static KIT_UNUSED void kit_lamps_begin(struct kit_lamps *l) { l->n_want = 0; }

static KIT_UNUSED void kit_lamps_add(struct kit_lamps *l, const char *names, uint64_t shots, unsigned rgb,
                                     int pattern, unsigned ms)
{
    struct kit_lamp_group *g;
    if ((!names || !names[0]) && !shots) return;
    if (l->n_want >= KIT_LAMP_GROUPS) return;
    g = &l->want[l->n_want++];
    g->names = names && names[0] ? names : 0;
    g->shots = g->names ? 0 : shots;
    g->rgb = rgb;
    g->pattern = pattern;
    g->ms = pattern == PM_LAMP_SOLID ? 0 : ms;
}

/* the inserts the port ties to these shot bits (the same shot names every port uses) */
static KIT_UNUSED void kit_lamps_shot(struct kit_lamps *l, uint64_t shots, unsigned rgb, int pattern, unsigned ms)
{
    kit_lamps_add(l, 0, shots, rgb, pattern, ms);
}

/* inserts by the game's own name, one or a comma-separated list (a port without the name skips it) */
static KIT_UNUSED void kit_lamps_name(struct kit_lamps *l, const char *names, unsigned rgb, int pattern, unsigned ms)
{
    kit_lamps_add(l, names, 0, rgb, pattern, ms);
}

static KIT_UNUSED int kit_group_same(const struct kit_lamp_group *a, const struct kit_lamp_group *b)
{
    if (a->shots != b->shots || a->rgb != b->rgb || a->pattern != b->pattern || a->ms != b->ms) return 0;
    if (!a->names || !b->names) return a->names == b->names;
    return kit_same(a->names, b->names);
}

/* 1 if the comma-separated list names `name` (the port's names, as pm_lamp_at gives them) */
static KIT_UNUSED int kit_names_have(const char *list, const char *name)
{
    const char *s = list;
    while (s && *s) {
        const char *e = s, *n = name;
        while (*e && *e != ',') e++;
        while (s < e && *s == ' ') s++;
        while (s < e && *n && (*s == *n || (*s >= 'a' && *s <= 'z' && *s - 32 == *n))) { s++; n++; }
        while (s < e && *s == ' ') s++;
        if (s == e && !*n) return 1;
        s = *e ? e + 1 : e;
    }
    return 0;
}

static KIT_UNUSED int kit_groups_have(const struct kit_lamp_group *g, unsigned n, const char *name, uint64_t shots)
{
    unsigned i;
    for (i = 0; i < n; i++)
        if ((g[i].names && kit_names_have(g[i].names, name)) || (g[i].shots && (g[i].shots & shots))) return 1;
    return 0;
}

/* "lights: shot 0x100000 ffaa00 solid; MASER READY ffffff blink 150" - one line a change, in the
 * mode's own log (the runtime's own lamp lines stop after 400 a boot) */
static KIT_UNUSED void kit_lamps_say(const struct kit_lamps *l)
{
    static const char *const pat[] = { "solid", "blink", "pulse", "chase" };
    char b[240];
    unsigned j, k = 0;
    for (j = 0; j < l->n_want && k + 48 < sizeof b; j++) {
        const struct kit_lamp_group *g = &l->want[j];
        int p = g->pattern >= 0 && g->pattern <= 3 ? g->pattern : 0;
        if (g->names) k += (unsigned)pm_snprintf(b + k, sizeof b - k, "%s%.40s", j ? "; " : "", g->names);
        else k += (unsigned)pm_snprintf(b + k, sizeof b - k, "%sshot 0x%llx", j ? "; " : "", (unsigned long long)g->shots);
        if (k + 24 < sizeof b)
            k += (unsigned)pm_snprintf(b + k, sizeof b - k, " %06x %s", g->rgb & 0xffffffu, pat[p]);
        if (g->ms && k + 8 < sizeof b)
            k += (unsigned)pm_snprintf(b + k, sizeof b - k, " %u", g->ms);
    }
    if (k >= sizeof b) k = sizeof b - 1;
    b[k] = 0;
    pm_log("lights: %s", l->n_want ? b : "none held");
}

static KIT_UNUSED void kit_lamps_commit(struct kit_lamps *l)
{
    unsigned j, changed = l->n_want != l->n_now;
    int i, n;
    for (j = 0; j < l->n_want && !changed; j++)
        if (!kit_group_same(&l->want[j], &l->now[j])) changed = 1;
    if (!changed) return;
    l->changes++;
    kit_lamps_say(l);
    if (pm_can(PM_CAN_LAMPS)) {
        /* hand back every insert the old groups held and the new ones do not name */
        n = pm_lamp_count();
        for (i = 0; i < n && l->n_now; i++) {
            uint64_t shots = 0;
            const char *name = pm_lamp_at(i, &shots);
            if (name && kit_groups_have(l->now, l->n_now, name, shots) && !kit_groups_have(l->want, l->n_want, name, shots))
                pm_lamp_release(name);
        }
        if (l->n_want && !l->prio_set) {
            pm_lamp_priority(KIT_LAMP_PRIORITY);
            l->prio_set = 1;
        }
        for (j = 0; j < l->n_want; j++) {
            const struct kit_lamp_group *g = &l->want[j];
            if (j < l->n_now && kit_group_same(g, &l->now[j])) continue;
            if (g->names) pm_lamp_set(g->names, g->rgb, g->pattern, g->ms);
            else pm_lamp_shot(g->shots, g->rgb, g->pattern, g->ms);
        }
    }
    for (j = 0; j < l->n_want; j++) l->now[j] = l->want[j];
    l->n_now = l->n_want;
}

/* every insert the mode holds, back to the game at once */
static KIT_UNUSED void kit_lamps_off(struct kit_lamps *l)
{
    l->n_want = 0;
    if (!l->n_now) return;
    if (pm_can(PM_CAN_LAMPS)) pm_lamp_release_all();
    l->changes++;
    l->n_now = 0;
    pm_log("lights: all handed back to the game");
}

/* ---- a hit answers (PAD-415) ----------------------------------------------------------------------
 * While one of ours runs the game's rules see no shots, so the game plays none of its own sounds or insert flashes
 * for them: a hit has to answer from here. Every hit that counts (kit_fresh) strobes the shot's inserts white for
 * KIT_HIT_FLASH_MS over whatever the mode lights them in (pm_lamp_flash), and plays one of the game's own hit
 * sounds, a step higher each hit (pm_hit_sound: on Godzilla its eight pitched orchestra hits, so a run of hits
 * climbs, and starts low again after the eighth). kit_hit_reset() starts the climb again (kit_begin does).
 * Nothing plays on a port without them. */
#define KIT_HIT_FLASH_MS 480
static unsigned kit_hits;
static KIT_UNUSED void kit_hit_reset(void) { kit_hits = 0; }
static KIT_UNUSED void kit_hit(uint64_t shot)
{
    int n = pm_hit_sounds();
    if (pm_can(PM_CAN_LAMPS)) pm_lamp_flash(shot, KIT_WHITE, KIT_HIT_FLASH_MS);
    if (n) pm_hit_sound((int)(kit_hits % (unsigned)n) + 1);
    kit_hits++;
}

/* A blink's period for a clock: slow with most of the time left, faster as it runs down, a flicker
 * in the last three seconds. Four steps only, so the inserts change a handful of times a mode. */
static KIT_UNUSED unsigned kit_hurry_ms(unsigned long left_ms, unsigned long total_ms)
{
    if (left_ms * 3 > total_ms * 2) return 700;
    if (left_ms * 3 > total_ms) return 400;
    if (left_ms > 3000) return 200;
    return 100;
}

/* ---- the tilt (item 157) -------------------------------------------------------------------------
 * The game's own tilt event (the third pendulum hit; MODE_SDK.md "Events"). The tilted ball's
 * ball_end comes only at its drain, seconds later, and a tilted game's lights go dark: a mode ends
 * on the tilt itself, so none of its inserts stays lit over a tilted playfield. */
static KIT_UNUSED int kit_is_tilt(unsigned id)
{
    static int tilt = -2;
    if (tilt == -2) tilt = pm_event("tilt");
    return tilt >= 0 && (int)id == tilt;
}

/* ---- a countdown with the game's own voice -------------------------------------------------- */
struct kit_timer { unsigned ticks, shown; int voice; };

static KIT_UNUSED void kit_timer_set(struct kit_timer *t, unsigned seconds, int voice)
{
    t->ticks = seconds * KIT_TICKS;
    t->shown = seconds;
    t->voice = voice;
}

static KIT_UNUSED void kit_timer_add(struct kit_timer *t, unsigned seconds)
{
    t->ticks += seconds * KIT_TICKS;
}

/* PAD-371: at least this many seconds left - a clock under it goes back up to it (the "ten seconds" call is not
 * said again; the 5..1 count is, when it gets there). 1 = it was put back up. */
static KIT_UNUSED int kit_timer_at_least(struct kit_timer *t, unsigned seconds)
{
    if (!t->ticks || t->ticks >= seconds * KIT_TICKS) return 0;
    t->ticks = seconds * KIT_TICKS;
    t->shown = seconds;
    return 1;
}

static KIT_UNUSED unsigned kit_timer_seconds(const struct kit_timer *t)
{
    return (t->ticks + KIT_TICKS - 1) / KIT_TICKS;
}

/* one tick; 1 = it just ran out. With `voice`, the game says "ten seconds" and counts 5..1. */
static KIT_UNUSED int kit_timer_tick(struct kit_timer *t)
{
    unsigned s;
    if (!t->ticks) return 0;
    t->ticks--;
    s = kit_timer_seconds(t);
    if (s != t->shown) {
        t->shown = s;
        if (t->voice && s == 10) pm_callout(pm_callout_id("ten_seconds"));
        if (t->voice && s >= 1 && s <= 5) pm_callout_nth(pm_callout_id("countdown"), s - 1);
    }
    return t->ticks == 0;
}

/* ---- a new game ------------------------------------------------------------------------------
 * mode_file.c's witness (MODE_SDK.md, "What marks a new game"): player 1's score falling to 0,
 * or pm_in_game() rising while it is 0; recognised once, then not again until player 1 scores
 * or pm_in_game() falls. Returns 1 on the tick a new game is seen. */
struct kit_game { int seen, was_in, was_zero, armed; };

static KIT_UNUSED int kit_new_game(struct kit_game *g)
{
    int in = pm_in_game(), zero = pm_score(1) == 0, fresh = 0;
    if (!g->seen) {
        g->seen = g->armed = 1;
        g->was_in = in;
        g->was_zero = zero;
        return 0;
    }
    if (!zero || (g->was_in && !in)) g->armed = 1;
    if (zero && g->armed && (!g->was_zero || (in && !g->was_in))) {
        g->armed = 0;
        fresh = 1;
    }
    g->was_in = in;
    g->was_zero = zero;
    return fresh;
}

/* ---- the pack ledger ---------------------------------------------------------------------------
 * What each pack mode did this game, per player: FINAL WARS lights from it. A WEAK definition in
 * every file that includes this header: the linker keeps ONE, so all the modes built into one
 * mode.so share it, and a mode built alone still links. FINAL WARS clears it at every new game. */
#define KIT_LEDGER_MODES 3
#define KIT_GHIDORAH     0
#define KIT_OXYGEN       1
#define KIT_MASER        2
struct kit_ledger_t {
    unsigned char played[5][KIT_LEDGER_MODES];   /* [player 1-4][mode]: started this game */
    unsigned char won[5][KIT_LEDGER_MODES];      /* ... and won (its success path) */
};
__attribute__((weak, visibility("hidden"))) struct kit_ledger_t kit_ledger;

static KIT_UNUSED void kit_ledger_note(unsigned which, unsigned player, int won)
{
    if (which >= KIT_LEDGER_MODES || player < 1 || player > 4) return;
    kit_ledger.played[player][which] = 1;
    if (won) kit_ledger.won[player][which] = 1;
}

/* ---- one of OUR modes at a time ----------------------------------------------------------------
 * pm_begin()/pm_end() keep our modes to one at a time; kit_running also tells the others WHICH
 * pack mode holds it, so a mode never flashes its qualification screen over another's (the
 * screens share one place). Weak and shared, like the ledger. */
__attribute__((weak, visibility("hidden"))) const char *kit_running;
/* A pack mode that asked to start while another of ours ran (item 157): a mode that is only
 * showing its total (ANGUIRUS after the game's battle) gives way at once when it sees this. */
__attribute__((weak, visibility("hidden"))) const char *kit_asked;
/* PAD-379: pm_ms() when one of ours last ended (0 = never). A shot that ends a mode (BIOLLANTE's final blow at the
 * Building) must not also START another one lit on the same shot (GODZILLA ANGRY's Building, emulator run fullA):
 * a mode started by a shot asks kit_just_ended() first. Weak and shared, like the ledger. */
__attribute__((weak, visibility("hidden"))) unsigned long kit_ended_ms;

static KIT_UNUSED int kit_begin(const char *name)
{
    if (!pm_begin()) {
        kit_asked = name;
        return 0;
    }
    kit_running = name;
    kit_asked = 0;
    kit_hit_reset();                       /* PAD-415: its hits climb from the bottom */
    return 1;
}

/* The mode's display priority (item 157; MODE_SDK.md "Display priority"), asked for right after
 * kit_begin. PAD-353: it no longer makes any display of the game's wait. On a Godzilla Premium the
 * Magna-Grab's screen waited for KING GHIDORAH's 180 and the game kept its magnet ON the whole time (it
 * holds the ball until that screen has played). Now the runtime only WATCHES: pm_display_covered() says
 * when a display of the game's has the screen, and the HUD keeps its middle words off it until it is gone. */
#define KIT_DISPLAY_MODE    180
#define KIT_DISPLAY_WIZARD  190     /* also jackpots wait; multiball and battle start screens are not shown */

static KIT_UNUSED int kit_display(unsigned priority)
{
    int held = pm_display_priority(priority);
    if (priority)
        pm_log("display priority %u %s", priority, held ? "noted: the game's displays still play as they come"
                                                           : "not watched (this port has no display lines)");
    return held;
}

static KIT_UNUSED void kit_end(void)
{
    pm_block_game_modes(0);                /* PAD-347: the game's modes may start again */
    pm_display_priority(0);                /* given up before pm_end (MODE_SDK.md) */
    pm_end();
    kit_running = 0;
    kit_ended_ms = pm_ms() ? pm_ms() : 1;
}

/* PAD-379: 1 = one of ours ended less than `ms` ago (the shot that ended it is not a start for the next) */
static KIT_UNUSED int kit_just_ended(unsigned long ms)
{
    return kit_ended_ms && pm_ms() - kit_ended_ms < ms;
}

/* The mode is over but its ENDING is still to play: the full-screen clip, then the total (hud-layers,
 * run t7). Giving the display priority up at the end let the game's award that waited through the mode
 * (FINAL WARS: POWERLINE ATTACK) take the one video surface 22 ms later, stopping the ending clip and
 * covering the total. pm_end_holding ends the mode (another of ours may start at once, and the hold
 * goes to it) and keeps the hold for `ms`. A drain or a tilt calls kit_end_now() after its end(), so
 * those hand the display back at the same tick. */
static KIT_UNUSED void kit_end_after(unsigned long ms)
{
    pm_block_game_modes(0);                /* PAD-347: its ending blocks nothing */
    if (!ms || !pm_end_holding((unsigned)ms)) {
        kit_end();
        return;
    }
    kit_running = 0;
    kit_ended_ms = pm_ms() ? pm_ms() : 1;
    pm_log("the ending keeps the screen for %lu s", ms / 1000);
}

static KIT_UNUSED void kit_hud_drop_now(void);    /* the HUD section, below */

/* PAD-411: one of the GAME's own light shows, by the port's name for it ("Strobe burst"), in the place of a kit
 * show: its start's and its end's (David, 2026-10-06: "mode start should be flashy and mode end should be more
 * subdued"). 1 = the game's plays; 0 = not on this game (a Pro, another title): the caller plays its own. */
static KIT_UNUSED int kit_game_show(const char *name, const char *why)
{
    if (!name || !pm_game_show_named(name)) return 0;
    pm_log("light show: the game's %s (%s)", name, why);
    return 1;
}

static KIT_UNUSED void kit_end_now(void)
{
    pm_display_priority(0);                /* an ending's hold, given up at once */
    /* PAD-301: and the mode's HUD with it. A drain or a tilt hands the screen to the game's own end-of-ball
     * bonus (or the tilt) at once; a total left up for TOTAL_SHOWN_MS sat on the bonus screen's words
     * (David's Premium, 2026-10-01: MASER BARRAGE ended by a drain, "text sitting over the top of other
     * text"). */
    kit_hud_drop_now();
}

/* ---- the stacking question -------------------------------------------------------------------
 * 1 = one of the game's own modes of `kinds` is active (the mode should wait); the port cannot
 * tell (-1) counts as none, once logged. */
static KIT_UNUSED int kit_stock_busy(unsigned kinds, const char *who, const char **what)
{
    static int said;
    int k = pm_stock_mode_running(kinds);
    if (k < 0) {
        if (!said) pm_log("%s: this port cannot tell when the game's own modes run - it does not wait for them", who);
        said = 1;
        return 0;
    }
    if (what) *what = k ? pm_stock_mode_what((unsigned)k) : "";
    return k > 0;
}

/* PAD-347: ISOLATED. After a machine run with the modes stacked on the game's own (their words aside), David
 * (2026-10-04): "there is still a bit too much overlap with other modes. i'd prefer to try them isolated from
 * other ones." So the pack's modes (ANGUIRUS apart: it exists to join the game's battles) keep to themselves:
 * - one starts only while none of the game's own modes runs (a battle, a multiball, a timed mode such as JET
 *   FIGHTER ATTACK) and fewer than two balls are in play; a refused start stays ready, so its qualifying shot
 *   after the game's mode starts it (kit_wait_game);
 * - one of the game's modes beginning while ours runs ends ours at once, its words, lights and display given
 *   back in the same tick, as a tilt does (kit_game_began). */
static KIT_UNUSED int kit_game_busy(const char *who, const char **what)
{
    int n = pm_can(PM_CAN_MULTIBALL) ? pm_balls_in_play() : -1;
    if (kit_stock_busy(PM_STOCK_BATTLE | PM_STOCK_MULTIBALL | PM_STOCK_ANY, who, what)) return 1;
    if (n < 2) return 0;
    if (what) *what = "a multiball";                         /* two balls in play, none of the game's */
    return 1;
}

/* PAD-399: 1 = `key` differs from what `last` (cap bytes) held, now remembered: say it. A line a shot can repeat
 * (a spinner asks on every spin) is said once until its reason changes; "" in `last` forgets. */
static KIT_UNUSED int kit_once(char *last, unsigned long cap, const char *key)
{
    if (kit_same(last, key)) return 0;
    pm_snprintf(last, cap, "%s", key);
    return 1;
}

/* 1 = wait: said once until the reason changes (PAD-399: a machine run's mode.log carried 107 of these, a
 * spinner asking on every spin); `then` says what starts it after. The game's mode ending forgets it. */
static KIT_UNUSED int kit_wait_game(const char *who, const char *why, const char *then)
{
    static char said[64];                                     /* the reason said: what is running */
    const char *what = 0;
    if (!kit_game_busy(who, &what)) {
        said[0] = 0;
        return 0;
    }
    if (!what || !what[0]) what = "one of the game's modes";
    if (kit_once(said, sizeof said, what)) pm_log("not started (%s): %s is running - still ready, %s", why, what, then);
    return 1;
}

/* PAD-379: 1 = the mode ended by itself (won, lost on its clock, its multiball over, a stop) - its ending call
 * plays; 0 = a drain, a tilt, the game moving on or one of the game's own modes beginning took it away, when the
 * game's own sounds (the bonus, the tilt, that mode's start) have the speakers. */
static KIT_UNUSED int kit_natural_end(const char *why)
{
    return !(kit_same(why, "ball ended") || kit_same(why, "tilted") || kit_same(why, "the game moved on") ||
             kit_same(why, "the game's own mode began"));
}

/* ---- PAD-379: the shield platform ------------------------------------------------------------------------------
 * Godzilla Premium/LE carries its shield targets on a platform a motor turns (pm_shield): AWAY, the game's home,
 * where the spinner side faces the player and the shields cannot be hit; or TOWARD the flippers. A mode that plays
 * the shield targets turns them in KIT_SHIELD_DELAY_MS after it starts (the ball that started it is clear of the
 * platform first) and back AWAY when it ends - unless the game's own mode began, which has the platform now. A
 * Pro's shield targets are fixed and face the player: nothing turns. kit_shields_reachable() says whether a shield
 * can be hit now: a mode puts nothing it NEEDS on the shields while it says 0 (still turning, or an operator
 * switched the motor off).
 * The GAME turns the platform away by itself when a shield target is hit while it faces the player (its own
 * Mechagodzilla shield reaction: emulator run shield2, 30 ms after each hit), and its ball search pulses it: the kit
 * turns it back KIT_SHIELD_BACK_MS after it was left facing away, for as long as the mode runs. */
#define KIT_SHIELD_DELAY_MS 1500
#define KIT_SHIELD_BACK_MS  1500           /* knocked away under the mode: toward the player again after this */
struct kit_shields { int asked; unsigned again; unsigned long due, away_since; };

static KIT_UNUSED void kit_shields_in(struct kit_shields *s)
{
    s->asked = 0;
    s->due = 0;
    if (pm_shield_position() < 0) return;                  /* fixed shields (a Pro) */
    s->due = pm_ms() + KIT_SHIELD_DELAY_MS;
}

static KIT_UNUSED void kit_shields_tick(struct kit_shields *s)
{
    if (s->asked) {
        if (pm_shield_position() != PM_SHIELD_AWAY) s->away_since = 0;
        else if (!s->away_since) s->away_since = pm_ms() ? pm_ms() : 1;
        else if (pm_ms() - s->away_since >= KIT_SHIELD_BACK_MS) {
            s->away_since = 0;
            s->again++;
            if (s->again <= 3 || s->again % 10 == 0)
                pm_log("the shields were turned away under the mode (a shield hit, the ball search): toward the "
                       "player again (%u)", s->again);
            pm_shield(PM_SHIELD_TOWARD);
        }
    }
    if (!s->due || pm_ms() < s->due) return;
    s->due = 0;
    if (pm_shield_position() == PM_SHIELD_TOWARD) {
        pm_log("the shields already face the player");
        return;
    }
    s->asked = pm_shield(PM_SHIELD_TOWARD);
    s->again = 0;
    s->away_since = 0;
    pm_log(s->asked ? "the shields turn toward the player" : "the shields stay away: the motor refused (switched off?)");
}

static KIT_UNUSED void kit_shields_out(struct kit_shields *s, const char *why)
{
    int asked = s->asked;
    s->asked = 0;
    s->due = 0;
    if (!asked) return;
    if (kit_same(why, "the game's own mode began")) {
        pm_log("the shields stay where they are: the game's own mode has the platform now");
        return;
    }
    if (pm_shield(PM_SHIELD_AWAY)) pm_log("the shields turn away again (%s)", why);
}

/* 1 = a shield target can be hit now: fixed shields, or the platform stopped facing the player */
static KIT_UNUSED int kit_shields_reachable(void)
{
    int at = pm_shield_position();
    return at < 0 || at == PM_SHIELD_TOWARD;
}

/* 1 = one of the game's own modes is running now (asked by a mode of ours that is running) */
static KIT_UNUSED int kit_game_began(void)
{
    return pm_aside() != 0;
}

/* PAD-347 (David, 2026-10-04: "isolated modes like our own custom ones that prevent the stock modes from
 * starting"): right after kit_begin, a mode BLOCKS the game's modes the port lets it refuse (on Godzilla Jet
 * Fighter Attack and Tesla Strike, which shots start) for as long as it runs, unless its assets file says `game_modes
 * give_way`. A multiball or a battle of the game's is never refused: kit_game_began still ends ours for those.
 * 1 = blocking. Given back in kit_end / kit_end_after / kit_end_now (and by the runtime when the mode ends). */
static KIT_UNUSED int kit_isolate_list(int give_way, const unsigned char *ids, int n);
static KIT_UNUSED int kit_isolate(int give_way)
{
    return kit_isolate_list(give_way, 0, 0);
}

/* PAD-363: with the mode's own list of the game's modes to hold off (its assets file's `block_modes`; none = the
 * port's checked defaults) */
static KIT_UNUSED int kit_isolate_list(int give_way, const unsigned char *ids, int n)
{
    if (!give_way) pm_block_list(ids, n);
    if (give_way) {
        pm_log("isolated: gives way - one of the game's modes starting ends it");
        return 0;
    }
    if (pm_block_game_modes(1)) {
        pm_log("isolated: blocks the game's modes the port lets it refuse while it runs (any other mode of the "
               "game's starting still ends it)");
        return 1;
    }
    pm_log("isolated: this port cannot block the game's modes - it gives way to them");
    return 0;
}

/* ---- the mode's HUD at the glass's EDGES (hud-layers) ----------------------------------------------
 * The card build puts ONE Sprite group per mode in the HUD scene (pinball_decryptor/plugins/stern/
 * mode_hud.py), laid out as the game's own battles are: the title and an instruction line above the
 * score panel, three counters across the top, a big award line, a timer badge on the left edge (the
 * stock BATTLE badge with the mode's label and icon, one slot above it) and a gauge of pips on the right
 * edge. The names are the build's (PadMode_<folder>_Hud_...). Texts are written only when they change
 * (every pm_set_text leaks a small string inside the game) and HIDDEN by writing a space - only a
 * Sprite may be shown or hidden (a Text's visibility slot is another virtual), so every piece that comes
 * and goes (the badge, the gauge, each pip's lit and dark picture) is its own Sprite group. A mode that
 * finds no HUD (another title, an older card) runs the same with nothing on the glass. */
#define KIT_HUD_PIPS   40             /* a bar gauge's slices (PAD-416); a pip gauge has up to 12 */
#define KIT_HUD_WORDS  48

struct kit_hud {
    const char *slug;                      /* the mode's folder */
    void *group, *timer, *timer2, *gauge, *pip_on[KIT_HUD_PIPS], *pip_off[KIT_HUD_PIPS];
    void *t_title, *t_line, *t_award, *t_awardsub, *t_timer, *t_timer2, *t_glabel, *t_c[3][3];
    unsigned tries;
    int found, up, timer_up, timer2_up, gauge_up, n_pips, pip_lit[KIT_HUD_PIPS];
    int aside;                             /* PAD-347: the kind of the game's mode it stepped aside for, 0 = none */
    int words;                             /* PAD-662: stepped aside for a screen of the game's (pm_game_words) */
    char w_title[KIT_HUD_WORDS], w_line[KIT_HUD_WORDS], w_award[KIT_HUD_WORDS], w_awardsub[KIT_HUD_WORDS];
    char w_timer[8], w_timer2[8], w_glabel[24], w_c[3][3][24];
    /* what is wanted (written to the glass when found and up) */
    char want_title[KIT_HUD_WORDS], want_line[KIT_HUD_WORDS], want_award[KIT_HUD_WORDS], want_awardsub[KIT_HUD_WORDS];
    char want_c[3][3][24], want_glabel[24];
    int want_timer, want_gauge;            /* -1 = hidden */
    int pips;                              /* pips in use: 0 = all the build made (kit_hud_pips) */
    unsigned long award_until, hide_at;
    int noting;                            /* up only for a qualification note */
    int metering;                          /* PAD-379: up only for a meter (kit_hud_meter) */
    int off;                               /* PAD-353: its words wait for a display of the game's */
    unsigned long note_left, off_since;    /* PAD-658: a note's time still to show, held while it waits */
    unsigned long checked_at;              /* PAD-390: the last look at the scene's HUD group */
    unsigned begun;                        /* PAD-413: pm_begun() when its mode last ran, or it was last down */
    int beside;                            /* PAD-658: its meter is a corner bar - up BESIDE another pack HUD */
    /* PAD-1886: a note that came while another HUD of the pack had the glass waits its turn here (the newest of this
     * HUD's), shown once that one is down, or dropped after KIT_NOTE_WAIT_MS (it is on the progress panel anyway) */
    char pend_big[KIT_HUD_WORDS], pend_sub[KIT_HUD_WORDS];
    unsigned pend_ms;
    unsigned long pend_at;                 /* 0 = none waiting */
    unsigned long clear_since;             /* PAD-1886: when the game's display last went (0 = it is up, or no wait) */
};

/* The pack's HUD that is up now: a HUD coming up takes the place of the one showing (a mode's TOTAL
 * from a moment ago). Weak and shared, like the ledger. */
__attribute__((weak, visibility("hidden"))) struct kit_hud *kit_hud_up;

/* PAD-1886: 1 while a HUD of the pack has words in the middle of the glass (a mode's lines, its total, a note), so
 * the other texts of ours wait for it: a video mode's SHOOT THE SCOOP while it is lit (vm_runtime.h). A meter alone
 * is on the right edge and does not count. Weak and shared, as kit_hud_up; a mode.so with no blocks mode has none. */
__attribute__((weak, visibility("hidden"))) int kit_middle_busy(void)
{
    const struct kit_hud *h = kit_hud_up;
    if (!h || !h->up || h->off) return 0;
    return !(h->metering && !h->want_award[0]);
}

static KIT_UNUSED void kit_hud_text(void *node, char *written, unsigned cap, const char *want)
{
    const char *w = want && want[0] ? want : " ";
    if (!node || kit_same(written, w)) return;
    kit_copy(written, cap, w);
    pm_set_text(node, written);
}

static KIT_UNUSED void *kit_hud_find1(const struct kit_hud *h, const char *fmt, int text, int k)
{
    char path[160];
    int n = pm_snprintf(path, sizeof path, "PadMode_%s_Hud", h->slug);
    if (fmt) n += pm_snprintf(path + n, sizeof path - (unsigned)n, fmt, h->slug, k, k);
    (void)n;
    return text ? pm_text("hud", path) : pm_node("hud", path);
}

/* Twice a second until found: the HUD scene can load after init. Found while the mode is not using
 * it, the whole group is hidden at once (a built HUD is visible until a mode hides it). */
static KIT_UNUSED void kit_hud_find(struct kit_hud *h)
{
    static const char *const cl[3] = { "Label", "Value", "Sub" };
    int k, j;
    char f[96];
    if (h->found || !h->slug || !pm_can(PM_CAN_SCREENS) || (h->tries++ % KIT_POLL) != 0) return;
    h->group = kit_hud_find1(h, 0, 0, 0);
    if (!h->group) return;
    h->found = 1;
    h->checked_at = pm_ms();
    h->t_title = kit_hud_find1(h, ".PadMode_%s_Hud_Title", 1, 0);
    h->t_line = kit_hud_find1(h, ".PadMode_%s_Hud_Line", 1, 0);
    h->t_award = kit_hud_find1(h, ".PadMode_%s_Hud_Award", 1, 0);
    h->t_awardsub = kit_hud_find1(h, ".PadMode_%s_Hud_AwardSub", 1, 0);
    h->timer = kit_hud_find1(h, ".PadMode_%s_Hud_Timer", 0, 0);
    if (h->timer) {
        char p[96];
        pm_snprintf(p, sizeof p, ".PadMode_%s_Hud_Timer.PadMode_%s_Hud_Timer_Num", h->slug, h->slug);
        h->t_timer = kit_hud_find1(h, p, 1, 0);
    }
    h->timer2 = kit_hud_find1(h, ".PadMode_%s_Hud_Timer2", 0, 0);      /* PAD-347: a card built before has none */
    if (h->timer2) {
        char p[96];
        pm_snprintf(p, sizeof p, ".PadMode_%s_Hud_Timer2.PadMode_%s_Hud_Timer2_Num", h->slug, h->slug);
        h->t_timer2 = kit_hud_find1(h, p, 1, 0);
    }
    for (k = 0; k < 3; k++)
        for (j = 0; j < 3; j++) {
            pm_snprintf(f, sizeof f, ".PadMode_%%s_Hud_C%%d_%s", cl[j]);
            h->t_c[k][j] = kit_hud_find1(h, f, 1, k + 1);
        }
    h->gauge = kit_hud_find1(h, ".PadMode_%s_Hud_Gauge", 0, 0);
    if (h->gauge) {
        char p[128];
        pm_snprintf(p, sizeof p, ".PadMode_%s_Hud_Gauge.PadMode_%s_Hud_Gauge_Label", h->slug, h->slug);
        h->t_glabel = kit_hud_find1(h, p, 1, 0);
        for (k = 0; k < KIT_HUD_PIPS; k++) {
            pm_snprintf(p, sizeof p, ".PadMode_%s_Hud_Gauge.PadMode_%s_Hud_G%d_On", h->slug, h->slug, k + 1);
            h->pip_on[k] = kit_hud_find1(h, p, 0, 0);
            pm_snprintf(p, sizeof p, ".PadMode_%s_Hud_Gauge.PadMode_%s_Hud_G%d_Off", h->slug, h->slug, k + 1);
            h->pip_off[k] = kit_hud_find1(h, p, 0, 0);
            if (!h->pip_on[k] || !h->pip_off[k]) break;
            h->pip_lit[k] = -1;
        }
        h->n_pips = k;
    }
    h->w_title[0] = h->w_line[0] = h->w_award[0] = h->w_awardsub[0] = h->w_timer[0] = h->w_timer2[0] = h->w_glabel[0] = 0;
    for (k = 0; k < 3; k++) for (j = 0; j < 3; j++) h->w_c[k][j][0] = 0;
    h->timer_up = h->timer2_up = h->gauge_up = -1;
    pm_show(h->group, h->up);
    pm_log("hud %s found: title %s, line %s, award %s, timer %s%s, counters %s, gauge %s (%d pips) - %s",
           h->slug, h->t_title ? "yes" : "NO", h->t_line ? "yes" : "NO", h->t_award ? "yes" : "NO",
           h->timer ? (h->t_timer ? "yes" : "no number") : "none", h->timer2 ? " (and its second slot)" : "",
           h->t_c[0][1] ? "yes" : "none", h->gauge ? "yes" : "none", h->n_pips,
           h->up ? "shown, the mode is using it" : "hidden until the mode uses it");
}

static KIT_UNUSED void kit_hud_show(struct kit_hud *h, int on)
{
    if (on && kit_hud_up && kit_hud_up != h) {
        struct kit_hud *o = kit_hud_up;
        o->up = 0;
        o->hide_at = 0;
        o->noting = 0;
        o->metering = 0;
        o->off = 0;
        if (o->group) pm_show(o->group, 0);
    }
    if (on) kit_hud_up = h;
    else if (kit_hud_up == h) kit_hud_up = 0;
    h->up = on;
    h->hide_at = 0;
    if (!on) {
        h->want_award[0] = h->want_awardsub[0] = 0;
        h->award_until = 0;
        h->noting = 0;
        h->metering = 0;
        h->aside = 0;                      /* PAD-347: said again the next time it is up beside a game mode */
        /* PAD-680: and its words waiting is looked at afresh. A note hidden while a display of the game's covered
         * it left this set, and the next note, shown under the game's battle TOTAL, never waited it out: its 3 s
         * ran under the TOTAL (emulator, KING KONG's ramps note after GODZILLA VS DESTROYAH) */
        h->off = 0;
    }
    if (h->group) pm_show(h->group, on);
}

/* whichever mode's HUD is up, down now (kit_end_now: a drain or a tilt) */
static KIT_UNUSED void kit_hud_drop_now(void)
{
    if (kit_hud_up) kit_hud_show(kit_hud_up, 0);
}

/* hide the HUD `ms` from now (0 = now): a mode's TOTAL stays up that long after its end */
static KIT_UNUSED void kit_hud_hide_in(struct kit_hud *h, unsigned ms)
{
    if (!ms) { kit_hud_show(h, 0); return; }
    h->hide_at = pm_ms() + ms;
}

/* the battle's own two lines: the mode's title (orange) and what to shoot (white) */
static KIT_UNUSED void kit_hud_title(struct kit_hud *h, const char *title, const char *line)
{
    if (title) kit_copy(h->want_title, sizeof h->want_title, title);
    if (line) kit_copy(h->want_line, sizeof h->want_line, line);
}

/* counter k (0-2, left to right): a label, a big value, a sub-label; all three 0/"" hides it */
static KIT_UNUSED void kit_hud_counter(struct kit_hud *h, int k, const char *label, const char *value, const char *sub)
{
    if (k < 0 || k > 2) return;
    kit_copy(h->want_c[k][0], sizeof h->want_c[k][0], label ? label : "");
    kit_copy(h->want_c[k][1], sizeof h->want_c[k][1], value ? value : "");
    kit_copy(h->want_c[k][2], sizeof h->want_c[k][2], sub ? sub : "");
}

/* the timer badge's seconds; -1 hides the badge */
static KIT_UNUSED void kit_hud_timer(struct kit_hud *h, int seconds) { h->want_timer = seconds; }

/* How many of the build's pips the gauge uses (a port with fewer of the shots than the card was built
 * for: ANGUIRUS's spikes on Godzilla Pro, two shield targets where Premium has three). The rest are hidden
 * rather than left dark, so a full charge reads full. 0 = all of them. Kept across the mode's starts. */
static KIT_UNUSED void kit_hud_pips(struct kit_hud *h, int n)
{
    h->pips = n;
}

/* the gauge: `level` pips of the build's count lit (-1 hides it), and its label */
static KIT_UNUSED void kit_hud_gauge(struct kit_hud *h, int level, const char *label)
{
    h->want_gauge = level;
    if (label) kit_copy(h->want_glabel, sizeof h->want_glabel, label);
}

/* ---- PAD-680: the progress panel - every mode's latest progress note as a standing badge --------------------
 * David's Premium, 2026-10-22: a progress note flashes for 3 s, and the game's own screens, its timed modes (the
 * middle of the screen 39% of a game, 50-70 s at a time) and its battles had it hidden or held most of the
 * time - "i almost never saw on-screen progress towards modes". So every progress note ALSO goes on a panel of
 * KIT_PROG_SLOTS badges at the right edge, built once into the HUD scene (mode_hud.build_huds: PadMode_Progress):
 * each slot holds every mode's badge (the one its timer wears - its label on the panel, its icon on the disc),
 * hidden; the kit shows the badge of the mode whose note is newest in slot 1, the next in slot 2, and writes the
 * slot's number: the shots the mode still needs, the number its note's sub line starts with ("4  -  SHOOT THE
 * LEFT RAMP" -> 4; a code mode's "5 RAMPS TO BIOLLANTE" -> 5; a note with none, READY, shows 0), for the player up, until that mode starts or the game
 * ends. Up through the game's shot screens; down while one of ours runs or has its TOTAL up, and while any mode of
 * the game's runs (pm_aside: a battle's RIGHT spins, a timed mode's TIME LEFT sit where it is - PAD-733, David's
 * v24 Emulate: "these HUD indicators need to duck when in super train loops (or whenever another mode has
 * indication that is here)"; a battle alone stepped it down before). Shared by every mode of the pack: weak, as
 * kit_hud_up. A card built before PAD-680 has no panel: nothing. PAD-690: the panel has up to 7 slots, the badges
 * scaled to fill the column (mode_hud.progress_layout); the kit uses the slots the panel has, up to KIT_PROG_SLOTS
 * (a PAD-680 card has 4), the newest notes in them, older ones dropping off. PAD-733 (David: "Ideally the HUD
 * indicator would show which shot to hit in small text where the number was"): at 0 a badge built with a READY
 * picture (the shot that starts the mode, kit_prog_ready) shows it in the number's place. */
#define KIT_PROG_SLOTS 16
struct kit_prog_row {
    char slug[32];                         /* the mode's folder: the key; "" = a free row */
    char num[8];                           /* the shots still needed, as its note said */
    unsigned player;
    unsigned long at;                      /* pm_ms() of its latest note: the order */
};
struct kit_prog_slot {
    void *num, *badge;                     /* the slot's number text; the badge shown in it (0 = none) */
    char slug[32], written[8];
};
struct kit_prog {
    struct kit_prog_row row[KIT_PROG_SLOTS];
    struct kit_prog_slot slot[KIT_PROG_SLOTS];
    void *group;
    int found, up;                         /* up: what the glass was last told (-1 = nothing yet) */
    unsigned slots;                        /* the slots the panel has (PAD-690) */
    unsigned tries;
    void *ready[KIT_PROG_SLOTS];           /* PAD-733: each slot's badge's READY picture (0 = none); after the rest, so a
                                            * mode built with an older kit shares the fields before it */
    signed char ready_on[KIT_PROG_SLOTS];  /* shown now: 1, 0, -1 = not said yet */
};
__attribute__((weak, visibility("hidden"))) struct kit_prog kit_prog;

static KIT_UNUSED void kit_prog_set(const char *slug, const char *big, const char *sub)
{
    char num[8];
    unsigned n = 0, i, k = KIT_PROG_SLOTS, p = pm_player();
    if (!slug || !big || !big[0] || p < 1 || p > 4) return;
    for (i = 0; sub && sub[i] && ((sub[i] >= '0' && sub[i] <= '9') || sub[i] == ',') && n < sizeof num - 1; i++)
        if (sub[i] != ',') num[n++] = sub[i];
    for (i = 0; !n && big[i] >= '0' && big[i] <= '9' && n < sizeof num - 1; i++)   /* a code mode's "5 RAMPS TO ..." */
        num[n++] = big[i];
    if (!n) num[n++] = '0';
    num[n] = 0;
    for (i = 0; i < KIT_PROG_SLOTS; i++)       /* its own row, else a free one, else the oldest */
        if (kit_prog.row[i].slug[0] && kit_prog.row[i].player == p && kit_same(kit_prog.row[i].slug, slug)) k = i;
    if (k == KIT_PROG_SLOTS)
        for (i = 0; i < KIT_PROG_SLOTS; i++)
            if (!kit_prog.row[i].slug[0]) { k = i; break; }
    if (k == KIT_PROG_SLOTS) {
        k = 0;
        for (i = 1; i < KIT_PROG_SLOTS; i++)
            if ((long)(kit_prog.row[i].at - kit_prog.row[k].at) < 0) k = i;
    }
    kit_copy(kit_prog.row[k].slug, sizeof kit_prog.row[k].slug, slug);
    kit_copy(kit_prog.row[k].num, sizeof kit_prog.row[k].num, num);
    kit_prog.row[k].player = p;
    kit_prog.row[k].at = pm_ms() ? pm_ms() : 1;
}

static KIT_UNUSED void kit_prog_clear(const char *slug)        /* the mode started (or 0: a game ended): its badge goes */
{
    unsigned i;
    for (i = 0; i < KIT_PROG_SLOTS; i++)
        if (kit_prog.row[i].slug[0] && (!slug || kit_same(kit_prog.row[i].slug, slug))) kit_prog.row[i].slug[0] = 0;
}

static KIT_UNUSED void *kit_prog_badge(unsigned k, const char *slug)
{
    char path[160];
    pm_snprintf(path, sizeof path, "PadMode_Progress.PadMode_Progress_S%u.PadMode_Progress_S%u_%s", k + 1, k + 1, slug);
    return pm_node("hud", path);
}

/* PAD-733: the badge's READY picture - the shot that starts the mode, in small letters where the number is, shown
 * at 0 in the number's place (mode_hud.progress_group: a mode whose start shot the build knows); 0 = none */
static KIT_UNUSED void *kit_prog_ready(unsigned k, const char *slug)
{
    char path[200];
    pm_snprintf(path, sizeof path, "PadMode_Progress.PadMode_Progress_S%u.PadMode_Progress_S%u_%s.PadMode_Progress_S%u_%s_Ready",
                k + 1, k + 1, slug, k + 1, slug);
    return pm_node("hud", path);
}

/* every tick, from every mode of the pack (the same answer from each; `mine` is the caller's folder, whose badges
 * it hides once when the panel is found - a built badge is visible until a mode hides it): find the panel, keep
 * its slots the player up's newest first, and show it when nothing of ours and no mode of the game's has the
 * glass */
static KIT_UNUSED void kit_prog_tick(const char *mine)
{
    static int hid_mine;
    unsigned i, j, n = 0, p = pm_player();
    unsigned order[KIT_PROG_SLOTS];
    int up;
    if (!pm_can(PM_CAN_SCREENS)) return;
    if (!kit_prog.found) {
        char path[96];
        if ((kit_prog.tries++ % KIT_POLL) != 0) return;
        kit_prog.group = pm_node("hud", "PadMode_Progress");
        if (!kit_prog.group) return;
        for (i = 0; i < KIT_PROG_SLOTS; i++) {
            pm_snprintf(path, sizeof path, "PadMode_Progress.PadMode_Progress_S%u.PadMode_Progress_S%u_Num", i + 1, i + 1);
            kit_prog.slot[i].num = pm_text("hud", path);
            kit_prog.slot[i].badge = 0;
            kit_prog.slot[i].slug[0] = kit_prog.slot[i].written[0] = 0;
            if (!kit_prog.slot[i].num) break;
        }
        kit_prog.slots = i;
        kit_prog.found = 1;
        kit_prog.up = -1;
        pm_log("progress panel found: %u badge slot(s) at the right edge", kit_prog.slots);
    }
    if (!hid_mine && mine) {
        for (i = 0; i < kit_prog.slots; i++) {
            void *b = kit_prog_badge(i, mine);
            if (b) pm_show(b, 0);
        }
        hid_mine = 1;
    }
    if (!pm_in_game()) kit_prog_clear(0);
    for (i = 0; i < KIT_PROG_SLOTS; i++) {
        if (!kit_prog.row[i].slug[0] || kit_prog.row[i].player != p) continue;
        for (j = n; j > 0 && (long)(kit_prog.row[order[j - 1]].at - kit_prog.row[i].at) < 0; j--) order[j] = order[j - 1];
        order[j] = i;
        n++;
    }
    up = n > 0 && pm_in_game() && !pm_running() && !pm_other_running()
         && !(kit_hud_up && !kit_hud_up->noting && !kit_hud_up->metering)
         && !pm_aside();
    if (up != kit_prog.up) {
        pm_show(kit_prog.group, up);
        if (kit_prog.up >= 0) pm_log("progress panel %s", up ? "up" : (n ? "down for now" : "empty"));
        kit_prog.up = up;
    }
    for (i = 0; i < kit_prog.slots; i++) {
        struct kit_prog_slot *s = &kit_prog.slot[i];
        const char *slug = i < n ? kit_prog.row[order[i]].slug : "";
        const char *num = i < n ? kit_prog.row[order[i]].num : " ";
        int ready;
        if (!kit_same(s->slug, slug)) {         /* another mode's badge in this slot (or none) */
            if (s->badge) pm_show(s->badge, 0);
            s->badge = slug[0] ? kit_prog_badge(i, slug) : 0;
            if (s->badge) pm_show(s->badge, 1);
            kit_prog.ready[i] = slug[0] ? kit_prog_ready(i, slug) : 0;
            kit_prog.ready_on[i] = -1;          /* built visible: said once either way */
            kit_copy(s->slug, sizeof s->slug, slug);
        }
        ready = kit_prog.ready[i] && kit_same(num, "0");
        if (kit_prog.ready[i] && ready != kit_prog.ready_on[i]) {
            pm_show(kit_prog.ready[i], ready);
            kit_prog.ready_on[i] = (signed char)ready;
        }
        kit_hud_text(s->num, s->written, sizeof s->written, ready ? " " : num);
    }
}

/* a big line and a smaller one under it, for `ms` (a jackpot, a head severed) */
static KIT_UNUSED void kit_hud_award(struct kit_hud *h, unsigned ms, const char *big, const char *sub)
{
    kit_copy(h->want_award, sizeof h->want_award, big ? big : "");
    kit_copy(h->want_awardsub, sizeof h->want_awardsub, sub ? sub : "");
    h->award_until = pm_ms() + ms;
}

/* A QUALIFICATION note on a HUD the mode is not using ("POWERLINES 2 OF 3"): its two lines for `ms`, then hidden,
 * lettered in the title and line places above the score panel (PAD-658: not the award line over the game's own). Polite: while another of the pack's HUDs is up (a mode running, or the total of
 * one that just ended) nothing is shown - a METER of another mode (kit_hud_meter) gives way to it. On a HUD
 * showing its own meter the note goes in the award line and the meter stays. 1 = shown. */
static KIT_UNUSED int kit_hud_note(struct kit_hud *h, unsigned ms, const char *big, const char *sub)
{
    int k;
    /* PAD-680: on the progress panel whatever becomes of the note - once: a note that waited its turn (PAD-1886) is
     * there already, and sending it again would move its mode back to the top over newer ones */
    if (!h->metering && big != h->pend_big) kit_prog_set(h->slug, big, sub);
    if (kit_hud_up && kit_hud_up != h && !kit_hud_up->metering) {
        /* PAD-1886: another HUD of the pack has the glass - this note waits its turn (one text at a time; David,
         * 2026-12-03, of five lines stacked on his Godzilla: "look at all the overlapping text here") */
        if (big != h->pend_big) kit_copy(h->pend_big, sizeof h->pend_big, big ? big : "");
        if (sub != h->pend_sub) kit_copy(h->pend_sub, sizeof h->pend_sub, sub ? sub : "");
        h->pend_ms = ms;
        if (!h->pend_at) pm_log("hud %s: its note waits its turn - %s's HUD has the glass", h->slug, kit_hud_up->slug);
        h->pend_at = pm_ms() ? pm_ms() : 1;
        return 0;
    }
    h->pend_at = 0;
    /* PAD-390 held a note while one of the game's modes or multiballs had the middle (its line IS the award line, in
     * the middle, with no place to step aside to). PAD-680 takes that back: on David's Premium the game's own timed
     * modes had the middle 39% of a game, 50-70 s at a time, and a note held through them was progress never seen.
     * A note shows at once, over whatever the game has up, as the code modes' did before PAD-390 - David: "it used
     * to work pretty well before we did the change to remove overlapping text" */
    if (h->up && !h->noting) return 0;
    h->want_title[0] = h->want_line[0] = 0;
    for (k = 0; k < 3; k++) kit_hud_counter(h, k, 0, 0, 0);
    h->want_timer = -1;
    if (!h->metering) h->want_gauge = -1;
    kit_hud_award(h, ms, big, sub);
    if (!h->up) kit_hud_show(h, 1);
    else if (h->beside && kit_hud_up != h) {        /* PAD-658: a corner meter's note has the middle for its time */
        if (kit_hud_up) kit_hud_show(kit_hud_up, 0);
        kit_hud_up = h;
    }
    h->noting = 1;
    h->hide_at = h->metering ? 0 : pm_ms() + ms;
    return 1;
}

/* PAD-379: a METER on a HUD the mode is not using - qualification progress that STAYS on the glass (David: "a
 * switch hit counter on the UI and feedback that it's progressing towards the mode"): the gauge on the right
 * edge, `level` pips lit, and its label, nothing in the middle. Call it every tick while it should show, and
 * with level -1 to take it down. It is the politest thing on the glass: it waits while another pack HUD is up (a
 * mode, a total, a note), a note or a mode of the pack takes its place at once, and it comes back by itself once
 * they are gone. A note of its own (kit_hud_note) goes in the award line above it and the meter stays.
 * PAD-658: a corner bar (`beside`, the top-right POWERUP-style meter, PAD-416) shares the glass instead (David:
 * "it should always be shown (whenever the HUD is shown)"): it comes up beside another pack HUD without taking its
 * place, nothing of another HUD's covers it, and only its own notes make it the pack's HUD (for their time). With
 * its own mode's HUD up (the mode, its TOTAL) a corner meter's level and label still follow. */
static KIT_UNUSED void kit_hud_meter(struct kit_hud *h, int level, const char *label)
{
    int k;
    if (level < 0) {
        if (!h->metering) return;
        h->metering = 0;
        if (h->up && h->noting) {
            if (h->award_until) h->hide_at = h->award_until;     /* its own note finishes first */
            else kit_hud_show(h, 0);
        }
        return;
    }
    if (h->up && !h->noting) {                       /* the mode itself has its HUD */
        if (h->beside) kit_hud_gauge(h, level, label);   /* PAD-658: a corner meter follows on (its TOTAL) */
        return;
    }
    if (kit_hud_up && kit_hud_up != h && !h->beside) return;   /* another pack HUD is up: wait for it */
    h->want_gauge = level;
    if (label) kit_copy(h->want_glabel, sizeof h->want_glabel, label);
    if (h->up && h->metering) return;
    h->want_title[0] = h->want_line[0] = 0;
    for (k = 0; k < 3; k++) kit_hud_counter(h, k, 0, 0, 0);
    h->want_timer = -1;
    if (!h->up) {
        h->want_award[0] = h->want_awardsub[0] = 0;
        h->award_until = 0;
        if (h->beside) {                             /* PAD-658: up beside whatever else is, in no one's place */
            h->up = 1;
            h->hide_at = 0;
            if (h->group) pm_show(h->group, 1);
        } else kit_hud_show(h, 1);
    }
    h->noting = 1;
    h->metering = 1;
    h->hide_at = 0;
}

/* PAD-347: STACKING (pm_aside). While one of the game's own modes runs, its title, instruction line and
 * counters have the places ours copy (David's Premium, 2026-10-03: ours sat word for word on JET FIGHTER
 * ATTACK's). Ours step aside the way ANGUIRUS has always stacked on a battle: the mode's two lines move
 * into the award line between the game's counters and its title (an award still takes that line for its
 * moment), the counters along the top are hidden, the gauge on the right edge stays, and the timer badge
 * moves one slot down while a battle's BATTLE badge has the top one (a card built before PAD-347 has no
 * second slot: the badge is hidden then rather than drawn over the game's). */
static KIT_UNUSED void kit_hud_aside_note(struct kit_hud *h, int aside)
{
    if (aside == h->aside) return;
    if (aside && !h->aside)
        pm_log("hud %s: aside for %s - its lines in the award line, its counters hidden%s", h->slug,
               pm_stock_mode_what((unsigned)aside), aside != (int)PM_STOCK_BATTLE ? ""
               : h->timer2 ? ", its badge one slot down" : ", its badge hidden (no second slot on this card)");
    else if (!aside)
        pm_log("hud %s: back in its places - the game's mode is over", h->slug);
    h->aside = aside;
}

/* PAD-390: every HUD of the pack on the glass at once, each with the words the card build gave it (David's
 * Premium, 2026-10-05, ball 2: CORE 20% TEMPERATURE, HURRY-UP 20,000,000, MULTIPLIER, both badge slots "00").
 * A HUD is authored visible and the mode hid it once, when it found it; the game had the scene back in its
 * authored state - a fresh copy of it, or its nodes shown again - and nothing hid ours again. So every 2 s
 * the HUD looks again: the group the scene has now is not the one it found (a fresh copy, or none), it is
 * found afresh (and hidden, or written whole while the mode uses it); the same group, its state is sent
 * again - hidden while the mode is not using it, else shown with its badge, gauge and pips re-sent. */
#define KIT_HUD_RECHECK_MS 2000

static KIT_UNUSED void kit_hud_recheck(struct kit_hud *h)
{
    void *g;
    int k;
    if (!h->found || pm_ms() - h->checked_at < KIT_HUD_RECHECK_MS) return;
    h->checked_at = pm_ms();
    g = kit_hud_find1(h, 0, 0, 0);
    if (g != h->group) {
        pm_log("hud %s: the game made its HUD scene again - %s", h->slug,
               g ? "found afresh" : "gone for now, looked for twice a second");
        h->found = 0;
        h->tries = 0;
        h->group = 0;                      /* never shown or hidden again: the old copy's */
        kit_hud_find(h);
        return;
    }
    pm_show(h->group, h->up);
    if (!h->up) return;
    h->timer_up = h->timer2_up = h->gauge_up = -1;
    for (k = 0; k < h->n_pips; k++) h->pip_lit[k] = -1;
}

#define KIT_NOTE_WAIT_MS 8000
/* PAD-1886: how long the game's display must be gone before a waiting note's words come back. Between two of the
 * game's displays the screen is clear for a frame or two (17 ms on David's Godzilla), and a note flashed in that gap */
#define KIT_CLEAR_MS 250

/* every tick: find, expire the award, and send the glass what changed */
static KIT_UNUSED void kit_hud_tick(struct kit_hud *h)
{
    int k, j, aside, low, off, covered, words;
    const char *title, *line, *award, *awardsub;
    kit_hud_find(h);
    kit_hud_recheck(h);
    kit_prog_tick(h->slug);                            /* PAD-680: the pack's progress panel */
    if (h->up && !h->noting && !h->metering) kit_prog_clear(h->slug);   /* the mode is running: its badge goes */
    if (h->pend_at) {                                  /* PAD-1886: a note waiting its turn */
        if (pm_ms() - h->pend_at >= KIT_NOTE_WAIT_MS) {
            h->pend_at = 0;
            pm_log("hud %s: its waiting note dropped - the glass was not free in %d ms", h->slug, KIT_NOTE_WAIT_MS);
        } else if (h->found && (!kit_hud_up || kit_hud_up == h || kit_hud_up->metering)) {
            pm_log("hud %s: its waiting note shows now (%lu ms late)", h->slug, pm_ms() - h->pend_at);
            kit_hud_note(h, h->pend_ms, h->pend_big, h->pend_sub);
        }
    }
    if (kit_gives_way(h->up && !h->metering, &h->begun)) {   /* a meter waits its turn by itself */
        pm_log("hud %s: another mode began - its %s gives way", h->slug, h->noting ? "note" : "ending");
        kit_hud_show(h, 0);
        return;
    }
    if (h->hide_at && pm_ms() >= h->hide_at) {
        kit_hud_show(h, 0);
        return;
    }
    if (h->award_until && pm_ms() >= h->award_until) {
        h->award_until = 0;
        h->want_award[0] = h->want_awardsub[0] = 0;
        if (h->beside && h->metering && kit_hud_up == h) kit_hud_up = 0;   /* PAD-658: its note is over, the bar stays */
    }
    if (!h->found || !h->up) return;
    /* PAD-353: a display of the game's has the screen (an award, a mode's start screen): its words are where
     * ours are, so ours are blank until it is gone; the badge and the gauge at the edges stay. PAD-390: a
     * qualification note's words too while one of the game's modes or multiballs has the middle - a note's line
     * is the award line already, so it has nowhere to step aside to */
    aside = pm_aside();
    covered = pm_display_covered();
    /* PAD-662: a screen of the game's own under the HUD (any one: Mechagodzilla's SHOOT TARGETS TO DISABLE BARRIER sat
     * under SUPER X2's line, PAD-658 run kiryu_r2 k15) letters its words in the title, line and counter places - ours
     * step aside as they do for the game's modes: the lines in the award line, the counters hidden; a note goes in the
     * award line, which those screens keep clear */
    words = !aside && pm_game_words();
    /* PAD-680 let a progress note show at once, over the game's own shot screens. PAD-1886 takes that back for the
     * game's awards and effects (pm_display_covered): on David's Godzilla a note sat on the game's TAIL WHIPS award,
     * five lines in one place. David chose one text at a time: the game's award first, the note right after it, for
     * the time it had (below). A screen of one of the game's modes is not covered - a note still shows through it
     * in the award line (PAD-662), which is what PAD-680 was for: those screens have the middle for a minute */
    off = covered || (h->noting && h->metering && aside);   /* a meter's note also waits out a game mode (PAD-390) */
    if (off) h->clear_since = 0;
    else if (h->off) {                       /* PAD-1886: its words back only once the screen settles (a meter's too) */
        unsigned long now = pm_ms();
        if (!h->clear_since) h->clear_since = now ? now : 1;
        if (now - h->clear_since < KIT_CLEAR_MS) off = 1;
    }
    if (h->noting && !h->metering && h->hide_at) {
        /* PAD-658: a note WAITS out a display of the game's (run agm_pro_r3: ANGUIRUS IS READY over the Pro's MASER
         * CANNON CHARGING), then shows for the time it had left; held up to KIT_NOTE_WAIT_MS, then let go */
        unsigned long now = pm_ms();
        if (off && !h->off) {
            h->note_left = h->hide_at > now ? h->hide_at - now : 0;
            h->off_since = now;
        }
        if (off && now - h->off_since < KIT_NOTE_WAIT_MS) h->hide_at = h->award_until = now + h->note_left;
    }
    if (off != h->off) {
        pm_log("hud %s: %s", h->slug, !off ? "its words are back"
               : covered ? "its words wait while a display of the game's has the screen"
               : "its note waits while the game's mode has the middle of the screen");
        h->off = off;
    }
    if (h->noting) aside = 0;                    /* a qualification note is in the award line already */
    kit_hud_aside_note(h, aside);
    if (words != h->words) {
        pm_log("hud %s: %s", h->slug, words ? (h->noting ? "a screen of the game's has its words up - the note in the award line"
                                                : "a screen of the game's has its words up - its lines in the award line, its counters hidden")
                                      : "the game's words are gone - back in its places");
        h->words = words;
    }
    title = h->want_title;
    line = h->want_line;
    award = h->want_award;
    awardsub = h->want_awardsub;
    if (off) {
        title = line = award = awardsub = "";
    } else if (h->noting && !h->metering) {
        /* PAD-680: a progress note is in the award line, in the middle, as the code modes' were: the place PAD-658
         * moved it to, above the score panel, is where the game letters the words of its own shot screens */
    } else if (h->noting && words) {
        /* PAD-662: the award line, clear of the game's screen's words */
    } else if (h->noting) {
        /* PAD-658: a corner meter's note goes where the game letters its own mode titles, above the score panel */
        title = award;
        line = awardsub;
        award = awardsub = "";
    } else if (aside || words) {
        if (!award[0] && !awardsub[0]) {
            award = title;
            awardsub = line;
        }
        title = line = "";
    }
    kit_hud_text(h->t_title, h->w_title, sizeof h->w_title, title);
    kit_hud_text(h->t_line, h->w_line, sizeof h->w_line, line);
    kit_hud_text(h->t_award, h->w_award, sizeof h->w_award, award);
    kit_hud_text(h->t_awardsub, h->w_awardsub, sizeof h->w_awardsub, awardsub);
    for (k = 0; k < 3; k++)
        for (j = 0; j < 3; j++)
            kit_hud_text(h->t_c[k][j], h->w_c[k][j], sizeof h->w_c[k][j], aside || words || off ? "" : h->want_c[k][j]);
    low = aside == (int)PM_STOCK_BATTLE;          /* the game's BATTLE badge has the top slot */
    if (h->timer) {
        int up = h->want_timer >= 0 && !low;
        if (up != h->timer_up) { pm_show(h->timer, up); h->timer_up = up; }
        if (up) {
            char b[8];
            pm_snprintf(b, sizeof b, "%02d", h->want_timer > 99 ? 99 : h->want_timer);
            kit_hud_text(h->t_timer, h->w_timer, sizeof h->w_timer, b);
        }
    }
    if (h->timer2) {
        int up = h->want_timer >= 0 && low;
        if (up != h->timer2_up) { pm_show(h->timer2, up); h->timer2_up = up; }
        if (up) {
            char b[8];
            pm_snprintf(b, sizeof b, "%02d", h->want_timer > 99 ? 99 : h->want_timer);
            kit_hud_text(h->t_timer2, h->w_timer2, sizeof h->w_timer2, b);
        }
    }
    if (h->gauge) {
        /* PAD-707 (David: "our rage meter is taking up space that is used for showing high scores for modes"): the
         * game letters its mode's MODE CHAMPION - HIGH SCORE / YOUR SCORE - top right, where a corner meter is, for as
         * long as one of its own modes or battles runs (emulator run26: up through a battle, not in plain play) - the
         * corner meter steps aside then */
        int up = h->want_gauge >= 0 && !(h->beside && pm_aside());
        if (up != h->gauge_up) { pm_show(h->gauge, up); h->gauge_up = up; }
        if (up) {
            kit_hud_text(h->t_glabel, h->w_glabel, sizeof h->w_glabel, h->want_glabel);
            for (k = 0; k < h->n_pips; k++) {
                int lit = k < h->want_gauge, gone = h->pips > 0 && k >= h->pips;
                int state = gone ? 2 : lit;        /* 2: a pip past the ones in use, both pictures hidden */
                if (state == h->pip_lit[k]) continue;
                pm_show(h->pip_on[k], state == 1);
                pm_show(h->pip_off[k], state == 0);
                h->pip_lit[k] = state;
            }
        }
    }
}

/* a mode's start: everything cleared, the badge and gauge hidden until asked, the group shown */
static KIT_UNUSED void kit_hud_begin(struct kit_hud *h, const char *title, const char *line)
{
    int k;
    h->noting = 0;
    h->metering = 0;
    h->hide_at = 0;
    h->want_award[0] = h->want_awardsub[0] = 0;
    h->award_until = 0;
    for (k = 0; k < 3; k++) kit_hud_counter(h, k, 0, 0, 0);
    h->want_timer = h->want_gauge = -1;
    h->want_glabel[0] = 0;
    kit_hud_title(h, title, line ? line : "");
    kit_hud_show(h, 1);
}

/* ---- LIGHT SHOWS at a mode's start and end (hud-layers) --------------------------------------------
 * David, 2026-09-26: "add some intricate light shows when the modes start and end. They should be
 * unique and colorful." A show is a short list of STEPS, each a pattern over the playfield's inserts by
 * their PLACE (the port's "at X,Y": x 0-300 across, y 0-600 down the playfield picture) for some ms, in
 * the step's colours. Every tick the show paints each placed insert (pm_lamp_paint: held in the mode's
 * layer, only a change reaches the game), and the GI strings (not placed) follow the step's GI setting:
 * dark for a spotlight show, flashed white on a strobe. When it ends every insert goes back to the game
 * and the mode's own shot lights are sent again. */
enum kit_fx {
    KIT_FX_BURST,        /* a ring from (x, y) outwards, colour a, trailing into colour b */
    KIT_FX_IMPLODE,      /* the same ring coming IN to (x, y) */
    KIT_FX_SWEEP_UP,     /* a band from the flippers to the top, a then b behind it */
    KIT_FX_SWEEP_DOWN,   /* the band from the top down */
    KIT_FX_SWEEP_LR,     /* left to right */
    KIT_FX_SWEEP_RL,     /* right to left */
    KIT_FX_SPIN,         /* a beam turning round (x, y): a on the beam, b off it */
    KIT_FX_RAINBOW,      /* the hue turns round (x, y) */
    KIT_FX_STROBE,       /* all a / all b, every `rate` ms */
    KIT_FX_SPARKLE,      /* b, with inserts flashing a at random */
    KIT_FX_FIRE,         /* a flickering blaze: b at the bottom rising into a */
    KIT_FX_PULSE,        /* all inserts breathing between a and b (a heartbeat when rate is short) */
    KIT_FX_CHASE_RING,   /* inserts in order round (x, y) lighting one after another */
    KIT_FX_FADE_OUT,     /* a fading to black */
    KIT_FX_BOLTS         /* lightning: jagged bands from the top striking down, a on b */
};
#define KIT_GI_KEEP   0   /* the GI does what the game says */
#define KIT_GI_DARK   1   /* the GI off: only the show lights the playfield */
#define KIT_GI_FLASH  2   /* the GI flashing white with a strobe */
struct kit_fx_step { int fx; unsigned ms; unsigned a, b; int x, y; unsigned rate; int gi; };
/* places on Godzilla's playfield picture (the port's lamp lines), for a show's (x, y) */
#define KIT_AT_CENTER     150, 330
#define KIT_AT_BUILDING   123, 202
#define KIT_AT_MASER       51, 417
#define KIT_AT_SHIELDS    199, 346
#define KIT_AT_FLIPPERS   150, 560
#define KIT_AT_TOP        150, 120
#define KIT_AT_MAGNA       89, 260
#define KIT_SHOW_STEPS 10
#define KIT_SHOW_LAMPS 128

struct kit_show {
    const char *name;
    struct kit_fx_step steps[KIT_SHOW_STEPS];
    int n, step, on;
    unsigned long t0, step_t0;
    unsigned seed;
    int gi[8], n_gi, placed;
};

static KIT_UNUSED unsigned kit_mix(unsigned a, unsigned b, int f256)       /* a..b by f/256 */
{
    int k, out = 0;
    if (f256 < 0) f256 = 0;
    if (f256 > 256) f256 = 256;
    for (k = 0; k < 3; k++) {
        int ca = (int)((a >> (16 - 8 * k)) & 255u), cb = (int)((b >> (16 - 8 * k)) & 255u);
        out |= ((ca + (cb - ca) * f256 / 256) & 255) << (16 - 8 * k);
    }
    return (unsigned)out;
}

static KIT_UNUSED unsigned kit_scale(unsigned c, int f256) { return kit_mix(0, c, f256); }

static KIT_UNUSED unsigned kit_hue(int h)             /* 0..1535 round the colour wheel, full brightness */
{
    int s = ((h % 1536) + 1536) % 1536, i = s / 256, f = s % 256;
    switch (i) {
    case 0: return PM_RGB(255, f, 0);
    case 1: return PM_RGB(255 - f, 255, 0);
    case 2: return PM_RGB(0, 255, f);
    case 3: return PM_RGB(0, 255 - f, 255);
    case 4: return PM_RGB(f, 0, 255);
    default: return PM_RGB(255, 0, 255 - f);
    }
}

static KIT_UNUSED unsigned kit_rand(unsigned *s)
{
    *s = *s * 1103515245u + 12345u;
    return (*s >> 16) & 0x7fffu;
}

static KIT_UNUSED int kit_isqrt(int v)
{
    int r = 0, b = 1 << 14;
    if (v <= 0) return 0;
    while (b > v) b >>= 2;
    while (b) {
        if (v >= r + b) { v -= r + b; r = (r >> 1) + b; } else r >>= 1;
        b >>= 2;
    }
    return r;
}

/* atan2 in 1/1536 turns (the hue wheel's), good to a few degrees */
static KIT_UNUSED int kit_angle(int dx, int dy)
{
    int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy, a;
    if (!ax && !ay) return 0;
    a = ax >= ay ? (ay * 192) / (ax ? ax : 1) : 384 - (ax * 192) / (ay ? ay : 1);   /* 0..384 = 0..90 deg */
    if (dx < 0) a = 768 - a;
    if (dy < 0) a = 1536 - a;
    return a % 1536;
}

static KIT_UNUSED void kit_show_start(struct kit_show *s, const char *name, const struct kit_fx_step *steps, int n)
{
    int i, k, cnt = pm_lamp_count();
    if (n > KIT_SHOW_STEPS) n = KIT_SHOW_STEPS;
    for (i = 0; i < n; i++) s->steps[i] = steps[i];
    s->n = n;
    s->name = name;
    s->step = 0;
    s->on = pm_can(PM_CAN_LAMPS) && n > 0;
    s->t0 = s->step_t0 = pm_ms();
    s->seed = (unsigned)s->t0 | 1u;
    s->n_gi = s->placed = 0;
    for (k = 0; k < cnt && k < KIT_SHOW_LAMPS; k++) {
        const char *nm = pm_lamp_at(k, 0);
        int x, y;
        if (pm_lamp_xy(k, &x, &y)) s->placed++;
        else if (nm && s->n_gi < 8 && nm[0] && (nm[0] == 'L' || nm[0] == 'U') && kit_names_have(
                     "LOWER PLAYFIELD GI-WHT(X9),UPPER PLAYFIELD GI-WHT(X12),LOWER PLAYFIELD GI-RED(X4),UPPER PLAYFIELD GI-RED(X9)", nm))
            s->gi[s->n_gi++] = k;
    }
    if (s->on) pm_log("show %s: %d step(s) over %d placed inserts, %d GI string(s)", name, n, s->placed, s->n_gi);
}

/* the colour of the insert at (x, y) for step st at `t` ms into it */
static KIT_UNUSED unsigned kit_fx_colour(struct kit_show *s, const struct kit_fx_step *st, int x, int y, int idx, unsigned t)
{
    int f = st->ms ? (int)((unsigned long)t * 256u / st->ms) : 256;     /* 0..256 through the step */
    int dx = x - st->x, dy = y - st->y, d, r, w, v;
    unsigned rate = st->rate ? st->rate : 100;
    switch (st->fx) {
    case KIT_FX_BURST:
    case KIT_FX_IMPLODE:
        d = kit_isqrt(dx * dx + dy * dy);
        r = st->fx == KIT_FX_BURST ? f * 700 / 256 : (256 - f) * 700 / 256;
        w = d - r;
        if (w > 0 && w < 60) return kit_scale(st->a, 256 - w * 4);          /* the ring's leading edge */
        if (w <= 0 && w > -140) return kit_mix(st->a, st->b, -w * 256 / 140); /* its wake */
        return w <= 0 ? st->b : 0;
    case KIT_FX_SWEEP_UP:
    case KIT_FX_SWEEP_DOWN:
        r = st->fx == KIT_FX_SWEEP_UP ? 640 - f * 720 / 256 : f * 720 / 256 - 40;
        w = st->fx == KIT_FX_SWEEP_UP ? y - r : r - y;
        if (w >= 0 && w < 50) return st->a;
        if (w >= 50) return kit_mix(st->a, st->b, (w - 50) * 3);
        return 0;
    case KIT_FX_SWEEP_LR:
    case KIT_FX_SWEEP_RL:
        r = st->fx == KIT_FX_SWEEP_LR ? f * 380 / 256 - 40 : 340 - f * 380 / 256;
        w = st->fx == KIT_FX_SWEEP_LR ? r - x : x - r;
        if (w >= 0 && w < 30) return st->a;
        if (w >= 30) return kit_mix(st->a, st->b, (w - 30) * 4);
        return 0;
    case KIT_FX_SPIN:
        v = (kit_angle(dx, dy) - (int)(t * 1536u / (rate * 8u))) % 1536;
        if (v < 0) v += 1536;
        return v < 160 ? st->a : v < 400 ? kit_mix(st->a, st->b, (v - 160) * 256 / 240) : st->b;
    case KIT_FX_RAINBOW:
        return kit_hue(kit_angle(dx, dy) + (int)(t * 1536u / (rate * 10u)) + kit_isqrt(dx * dx + dy * dy) * 2);
    case KIT_FX_STROBE:
        return (t / rate) % 2 ? st->b : st->a;
    case KIT_FX_SPARKLE:
        return ((kit_rand(&s->seed) + (unsigned)idx * 7u) % 100u) < 18u ? st->a : st->b;
    case KIT_FX_FIRE:
        v = (int)(kit_rand(&s->seed) % 90u);
        w = (600 - y) * 256 / 600;                                           /* 0 at the flippers */
        return kit_scale(kit_mix(st->b, st->a, w + v - 45), 150 + v);
    case KIT_FX_PULSE:
        v = (int)((t % (rate * 2u)) * 512u / (rate * 2u));
        v = v < 256 ? v : 512 - v;
        return kit_mix(st->b, st->a, v);
    case KIT_FX_CHASE_RING:
        v = (kit_angle(dx, dy) * 12 / 1536 + 12 - (int)((t / rate) % 12u)) % 12;
        return v == 0 ? st->a : v == 1 ? kit_scale(st->a, 110) : st->b;
    case KIT_FX_FADE_OUT:
        return kit_scale(st->a, 256 - f);
    case KIT_FX_BOLTS:
        v = (int)((t / rate) % 5u);                                          /* five strikes */
        r = 40 + v * 55 + (int)((unsigned)(y * 13 + v * 71) % 40u) - 20;     /* the bolt's jagged x */
        w = x - r;
        if (w < 0) w = -w;
        return w < 18 && (t % rate) < rate * 2 / 3 ? st->a : st->b;
    }
    return 0;
}

/* Every tick while the show runs. `lamps` is the mode's own shot lights, sent again at the end.
 * Returns 1 while it runs. */
static KIT_UNUSED int kit_show_tick(struct kit_show *s, struct kit_lamps *lamps)
{
    const struct kit_fx_step *st;
    unsigned long now = pm_ms();
    unsigned t;
    int k, cnt;
    if (!s->on) return 0;
    while (s->step < s->n && now - s->step_t0 >= s->steps[s->step].ms) {
        s->step_t0 += s->steps[s->step].ms;
        s->step++;
    }
    if (s->step >= s->n) {
        s->on = 0;
        pm_lamp_release_all();
        if (lamps) lamps->n_now = 0;       /* the mode's own lights: all sent again at its next commit */
        pm_log("show %s: over, %lu ms", s->name, now - s->t0);
        return 0;
    }
    st = &s->steps[s->step];
    t = (unsigned)(now - s->step_t0);
    cnt = pm_lamp_count();
    for (k = 0; k < cnt && k < KIT_SHOW_LAMPS; k++) {
        int x, y;
        if (pm_lamp_xy(k, &x, &y)) pm_lamp_paint(k, kit_fx_colour(s, st, x, y, k, t));
    }
    for (k = 0; k < s->n_gi; k++) {
        if (st->gi == KIT_GI_DARK) pm_lamp_paint(s->gi[k], 0);
        else if (st->gi == KIT_GI_FLASH) pm_lamp_paint(s->gi[k], ((t / (st->rate ? st->rate : 100)) % 2) ? 0 : KIT_WHITE);
        else pm_lamp_release(pm_lamp_at(s->gi[k], 0));
    }
    return 1;
}

static KIT_UNUSED void kit_show_stop(struct kit_show *s, struct kit_lamps *lamps)
{
    if (!s->on) return;
    s->on = 0;
    pm_lamp_release_all();
    if (lamps) lamps->n_now = 0;
}

/* ---- PAD-1405: bar meters and the screen fade ----------------------------------------------------------------------
 * Built by the card build as screens of the mode's own, on every title that takes a mode's screens (mode_meters.py):
 *   a METER "PadMode_<slug>_Meter<k>": a frame, its words ("..._Meter<k>_Words") and KIT_METER_LEVELS fill pictures
 *     ("..._Meter<k>_L<j>": the bar filled to j of them). kit_meter_set(m, value, most, words) shows the one value out
 *     of most comes to (none at 0, all of them at most), and the words when given (written only when they change);
 *   a FADE "PadMode_<slug>_Fade<k>": KIT_FADE_LEVELS pictures of one colour over the whole glass at stepped strengths.
 *     kit_fade_to(f, percent, ms) goes from where it is to percent (0 clear, 100 the colour full) over ms; 0 ms = at once.
 * Call kit_meter_tick / kit_fade_tick every tick: they find the nodes (twice a second until the scene has loaded, then
 * every one hidden at once: a built screen is visible until a mode hides it) and write only what changed. A card built
 * without them finds nothing and shows nothing; the mode runs. */
#define KIT_METER_LEVELS 20
#define KIT_FADE_LEVELS  16

struct kit_meter {
    const char *scene;                       /* "hud": the role the port names */
    char node[64];                           /* PadMode_<slug>_Meter<k> */
    void *group, *words, *lvl[KIT_METER_LEVELS];
    int found, n, up, shown;                 /* shown: the level on the glass now */
    int want_up, want;                       /* what the mode asked for */
    unsigned tries;
    char said[48], say[48];
};

static KIT_UNUSED void kit_meter_init(struct kit_meter *m, const char *scene, const char *node)
{
    int k;
    m->scene = scene;
    for (k = 0; k < (int)sizeof m->node - 1 && node[k]; k++) m->node[k] = node[k];
    m->node[k] = 0;
    m->found = m->n = m->up = m->shown = m->want_up = m->want = 0;
    m->tries = 0;
    m->said[0] = m->say[0] = 0;
}

static KIT_UNUSED int kit_meter_find(struct kit_meter *m)
{
    char p[160];
    int j;
    if (m->found) return 1;
    if (!m->node[0] || !pm_can(PM_CAN_SCREENS) || (m->tries++ % KIT_POLL) != 0) return 0;
    m->group = pm_node(m->scene, m->node);
    if (!m->group) return 0;
    pm_snprintf(p, sizeof p, "%s.%s_Words", m->node, m->node);
    m->words = pm_text(m->scene, p);
    for (j = 0; j < KIT_METER_LEVELS; j++) {
        pm_snprintf(p, sizeof p, "%s.%s_L%d", m->node, m->node, j + 1);
        m->lvl[j] = pm_node(m->scene, p);
        if (!m->lvl[j]) break;
        pm_show(m->lvl[j], 0);
    }
    m->n = j;
    pm_show(m->group, 0);                    /* built shown, as every screen is */
    m->found = 1;
    m->up = m->shown = 0;
    m->said[0] = 0;
    pm_log("meter %s found: %d levels, words %s", m->node, m->n, m->words ? "yes" : "none");
    return 1;
}

/* the level `value` out of `most` comes to: 0 only at 0 (or less), all of them only at most (or more) */
static KIT_UNUSED int kit_meter_level(long long value, long long most, int n)
{
    long long l;
    if (most <= 0 || value <= 0 || n <= 0) return 0;
    if (value >= most) return n;
    l = (value * n + most / 2) / most;
    if (l < 1) l = 1;
    if (l >= n) l = n - 1;
    return (int)l;
}

static KIT_UNUSED void kit_meter_set(struct kit_meter *m, long long value, long long most, const char *words)
{
    int k;
    m->want_up = 1;
    m->want = kit_meter_level(value, most, KIT_METER_LEVELS);
    if (words) {
        for (k = 0; k < (int)sizeof m->say - 1 && words[k]; k++) m->say[k] = words[k];
        m->say[k] = 0;
    }
}

static KIT_UNUSED void kit_meter_hide(struct kit_meter *m) { m->want_up = 0; }

static KIT_UNUSED void kit_meter_tick(struct kit_meter *m)
{
    int lvl, k;
    if (!kit_meter_find(m)) return;
    if (m->want_up != m->up) {
        pm_show(m->group, m->want_up);
        m->up = m->want_up;
    }
    if (!m->up) return;
    /* a card built with fewer levels than KIT_METER_LEVELS: the same share of them */
    lvl = m->n == KIT_METER_LEVELS ? m->want : (m->want * m->n + KIT_METER_LEVELS / 2) / KIT_METER_LEVELS;
    if (m->want > 0 && lvl < 1 && m->n > 0) lvl = 1;
    if (lvl != m->shown) {
        if (m->shown > 0 && m->shown <= m->n) pm_show(m->lvl[m->shown - 1], 0);
        if (lvl > 0 && lvl <= m->n) pm_show(m->lvl[lvl - 1], 1);
        m->shown = lvl;
    }
    if (m->words && m->say[0]) {
        for (k = 0; m->say[k] && m->say[k] == m->said[k]; k++)
            ;
        if (m->say[k] != m->said[k]) {
            pm_set_text(m->words, m->say);
            for (k = 0; k < (int)sizeof m->said - 1 && (m->said[k] = m->say[k]) != 0; k++)
                ;
            m->said[sizeof m->said - 1] = 0;
        }
    }
}

struct kit_fade {
    const char *scene;
    char node[64];                           /* PadMode_<slug>_Fade<k> */
    void *group, *lvl[KIT_FADE_LEVELS];
    int found, n, shown;                     /* the step on the glass now (0 = none) */
    int from, to;                            /* percent */
    unsigned long t0, ms;
    unsigned tries;
};

static KIT_UNUSED void kit_fade_init(struct kit_fade *f, const char *scene, const char *node)
{
    int k;
    f->scene = scene;
    for (k = 0; k < (int)sizeof f->node - 1 && node[k]; k++) f->node[k] = node[k];
    f->node[k] = 0;
    f->found = f->n = f->shown = f->from = f->to = 0;
    f->t0 = f->ms = 0;
    f->tries = 0;
}

/* where the fade is now, in percent */
static KIT_UNUSED int kit_fade_now(const struct kit_fade *f)
{
    unsigned long el;
    if (!f->ms) return f->to;
    el = pm_ms() - f->t0;
    if (el >= f->ms) return f->to;
    return f->from + (int)((long)(f->to - f->from) * (long)el / (long)f->ms);
}

static KIT_UNUSED void kit_fade_to(struct kit_fade *f, int percent, int ms)
{
    if (percent < 0) percent = 0;
    if (percent > 100) percent = 100;
    f->from = kit_fade_now(f);
    f->to = percent;
    f->t0 = pm_ms();
    f->ms = ms > 0 ? (unsigned long)ms : 0;
    pm_log("fade %s: %d%% to %d%% over %d ms", f->node, f->from, percent, ms > 0 ? ms : 0);
}

static KIT_UNUSED void kit_fade_off(struct kit_fade *f) { f->from = f->to = 0; f->ms = 0; }

static KIT_UNUSED void kit_fade_tick(struct kit_fade *f)
{
    char p[160];
    int j, step;
    if (!f->found) {
        if (!f->node[0] || !pm_can(PM_CAN_SCREENS) || (f->tries++ % KIT_POLL) != 0) return;
        f->group = pm_node(f->scene, f->node);
        if (!f->group) return;
        for (j = 0; j < KIT_FADE_LEVELS; j++) {
            pm_snprintf(p, sizeof p, "%s.%s_L%d", f->node, f->node, j + 1);
            f->lvl[j] = pm_node(f->scene, p);
            if (!f->lvl[j]) break;
            pm_show(f->lvl[j], 0);
        }
        f->n = j;
        pm_show(f->group, 0);                /* built shown, as every screen is */
        f->found = 1;
        f->shown = 0;
        pm_log("fade %s found: %d steps", f->node, f->n);
    }
    step = (kit_fade_now(f) * f->n + 50) / 100;
    if (step == 0 && kit_fade_now(f) > 0 && f->n > 0) step = 1;
    if (step == f->shown) return;
    if (f->shown > 0) pm_show(f->lvl[f->shown - 1], 0);
    if (step > 0) pm_show(f->lvl[step - 1], 1);
    if ((step > 0) != (f->shown > 0)) pm_show(f->group, step > 0);
    f->shown = step;
}

/* ---- PAD-1404: a menu picked with the flippers ----------------------------------------------------------------------
 * A list on the screen the player picks from, as Stern's own choose screens do (X-Men 2.0's episode through the portal,
 * a mutant or roster pick at the game's start, any "choose your mode"): the left flipper button moves up, the right one
 * down (both wrap), Action or Start takes the item highlighted, and when its time runs out the highlighted one is taken
 * (it opens on the default, so a player who does nothing gets the default). The card build (mode_menus.py) adds the
 * menu's screens to the title's HUD scene: "PadMode_<slug>_Menu<k>" (the panel, its words the title), its rows
 * "..._Menu<k>_R<j>" (j 1..KIT_MENU_ROWS: the item's words over a highlight bar "<row>.<row>_Hi" shown on the row the
 * cursor is on) and "..._Menu<k>_Foot" (what the buttons do and the seconds left). More items than rows scroll.
 * While it is open:
 *   - the buttons are the menu's: pm_button_hide every tick (the game sees no Start, no Action launch, no lane change
 *     from them; the flippers still flip) and kit_menu_shot answers 1 for their shots, so the mode does not act on
 *     them too;
 *   - the ball is held as `hold` says: KIT_MENU_HOLD_SCOOP holds it in the scoop (pm_scoop_hold: the running mode, on a
 *     title with a scoop; the kick-out comes at most 10 s after the ball settled, so the menu's time is cut to 9 s),
 *     KIT_MENU_HOLD_LANE is for a menu at a ball's start with the ball in the shooter lane (the launch button is the
 *     menu's; a plunge - any playfield switch - takes the item highlighted, the game moving on), KIT_MENU_HOLD_NONE
 *     holds nothing.
 * kit_menu_tick every tick: it finds the screens (twice a second until the scene has loaded, then every one hidden at
 * once), draws what changed, renews the hide and runs the clock; it answers the item taken (0..n-1) on the tick it is
 * taken, else -1. A game's end closes it with nothing taken. A card built without the screens finds none: the menu
 * still runs, picks and logs, unseen.
 * PAD-1464: one opened while the game's own start-of-game film plays (pm_start_film: a whole-game mode's menu at the
 * game's start, under Uncanny X-Men's 15 s GameIntro) waits for it: it is not drawn, its time does not run and its
 * buttons stay the game's until the film is over, then it comes up with its whole time. A lane menu's plunge meanwhile
 * still takes the one it opened on. */
#define KIT_MENU_ROWS   5
#define KIT_MENU_ITEMS  12
#define KIT_MENU_HOLD_NONE  0
#define KIT_MENU_HOLD_LANE  1
#define KIT_MENU_HOLD_SCOOP 2
#define KIT_MENU_MIN_MS 3000u
#define KIT_MENU_MAX_MS 60000u
#define KIT_MENU_SCOOP_MAX_MS 10000u

struct kit_menu {
    const char *scene;                       /* "hud" */
    char node[64];                           /* PadMode_<slug>_Menu<k> */
    void *panel, *title, *footg, *foot, *rowg[KIT_MENU_ROWS], *roww[KIT_MENU_ROWS], *hi[KIT_MENU_ROWS];
    int found, rows;
    unsigned tries;
    /* the menu as asked */
    const char *head, *items[KIT_MENU_ITEMS];
    int n, dflt, hold;
    unsigned long ms;
    /* while it is open */
    int open, at, top, taken, fresh;         /* taken: 1 + the item last picked (0 none); fresh: not yet answered */
    int film;                                /* PAD-1464: open, waiting for the game's start film to end */
    int first;                               /* PAD-2829: set by the app's saved progress question: every other menu
                                              * waits for it as for the film (pm_start_busy), and Start stays the
                                              * game's: it goes on adding players. Action picks, or the launch */
    unsigned long t0;
    unsigned long lane;                      /* PAD-2829: a `first` menu's ball: 0 not seen in the shooter lane, 1 in it,
                                              * else when it left */
    uint64_t left, right, pick, action, buttons;   /* the button shots (pm_shot), resolved at the open */
    unsigned levels;                         /* PAD-2829: this build's flipper buttons are no shots: the buttons read
                                              * with pm_input instead (1u << PM_BTN_LEFT ...); 0 = the shots */
    /* on the glass */
    int up, shown_at, shown_top, shown_n;
    long shown_secs;
    const char *shown_head;
};

/* something else has the glass at the game's start */
static KIT_UNUSED int kit_menu_waits(const struct kit_menu *m)
{
    return m->first ? pm_start_film() : pm_start_busy();
}

/* its buttons held back from the game (on), renewed every tick, or given back: the number held back */
static KIT_UNUSED int kit_menu_hide(const struct kit_menu *m, int on)
{
    if (!on) return pm_button_hide(0);
    return m->levels ? pm_input_hide(m->levels) : m->buttons ? pm_button_hide(m->buttons) : 0;
}

static KIT_UNUSED void kit_menu_init(struct kit_menu *m, const char *scene, const char *node)
{
    int k;
    m->scene = scene;
    for (k = 0; k < (int)sizeof m->node - 1 && node[k]; k++) m->node[k] = node[k];
    m->node[k] = 0;
    m->found = m->rows = m->open = m->up = m->n = m->fresh = 0;
    m->tries = 0;
    m->taken = 0;
    m->head = 0;
}

static KIT_UNUSED int kit_menu_find(struct kit_menu *m)
{
    char p[192], r[96];
    int j;
    if (m->found) return 1;
    if (!m->node[0] || !pm_can(PM_CAN_SCREENS) || (m->tries++ % KIT_POLL) != 0) return 0;
    m->panel = pm_node(m->scene, m->node);
    if (!m->panel) return 0;
    pm_snprintf(p, sizeof p, "%s.%s_Words", m->node, m->node);
    m->title = pm_text(m->scene, p);
    pm_snprintf(r, sizeof r, "%s_Foot", m->node);
    m->footg = pm_node(m->scene, r);
    pm_snprintf(p, sizeof p, "%s.%s_Words", r, r);
    m->foot = pm_text(m->scene, p);
    if (m->footg) pm_show(m->footg, 0);
    for (j = 0; j < KIT_MENU_ROWS; j++) {
        pm_snprintf(r, sizeof r, "%s_R%d", m->node, j + 1);
        m->rowg[j] = pm_node(m->scene, r);
        if (!m->rowg[j]) break;
        pm_snprintf(p, sizeof p, "%s.%s_Words", r, r);
        m->roww[j] = pm_text(m->scene, p);
        pm_snprintf(p, sizeof p, "%s.%s_Hi", r, r);
        m->hi[j] = pm_node(m->scene, p);
        if (m->hi[j]) pm_show(m->hi[j], 0);
        pm_show(m->rowg[j], 0);
    }
    m->rows = j;
    pm_show(m->panel, 0);                    /* built shown, as every screen is */
    m->found = 1;
    m->up = 0;
    m->shown_at = m->shown_top = m->shown_n = -1;
    m->shown_secs = -1;
    m->shown_head = 0;
    pm_log("menu %s found: %d rows, title %s, foot %s", m->node, m->rows, m->title ? "yes" : "none",
           m->foot ? "yes" : "none");
    return 1;
}

/* the first row shown so that item `at` is on the glass, scrolled as little as can be from `top` */
static KIT_UNUSED int kit_menu_top(int at, int top, int n, int rows)
{
    if (rows <= 0 || n <= rows) return 0;
    if (at < top) top = at;
    if (at >= top + rows) top = at - rows + 1;
    if (top > n - rows) top = n - rows;
    return top < 0 ? 0 : top;
}

/* 1 = this game has an Action button the menu reads */
static KIT_UNUSED int kit_menu_action(const struct kit_menu *m)
{
    return m->action || (m->levels >> PM_BTN_ACTION & 1u);
}

/* open it: `head` over `items` (n of them, at most KIT_MENU_ITEMS; kept by pointer, so static strings), the cursor on
 * `dflt`, `ms` before the highlighted one is taken (KIT_MENU_MIN_MS..KIT_MENU_MAX_MS), the ball held as `hold` says.
 * 1 = open; 0 = no items, not in a game, or this menu is open already */
static KIT_UNUSED int kit_menu_open(struct kit_menu *m, const char *head, const char *const *items, int n, int dflt,
                                    unsigned long ms, int hold)
{
    int k;
    if (m->open || n <= 0 || !pm_in_game()) return 0;
    if (n > KIT_MENU_ITEMS) n = KIT_MENU_ITEMS;
    for (k = 0; k < n; k++) m->items[k] = items[k] ? items[k] : "";
    m->head = head ? head : "";
    m->n = n;
    m->dflt = dflt >= 0 && dflt < n ? dflt : 0;
    if (ms < KIT_MENU_MIN_MS) ms = KIT_MENU_MIN_MS;
    if (ms > KIT_MENU_MAX_MS) ms = KIT_MENU_MAX_MS;
    m->hold = hold;
    m->left = pm_shot("Left flipper button");
    m->right = pm_shot("Right flipper button");
    m->action = pm_shot("Action button");
    m->pick = m->action | (m->first ? 0 : pm_shot("Start button"));
    m->buttons = m->left | m->right | m->pick;
    m->levels = 0;
    if (!m->left || !m->right) {             /* PAD-2829: most Spike 3 builds: no flipper button shots */
        const struct pm_input *in = pm_input();
        if (in->b[PM_BTN_LEFT].known && in->b[PM_BTN_RIGHT].known) {
            for (k = 0; k < PM_BTN_N; k++)
                if (in->b[k].known && !(m->first && k == PM_BTN_START)) m->levels |= 1u << k;
            m->left = m->right = m->pick = m->action = m->buttons = 0;
        }
    }
    if (hold == KIT_MENU_HOLD_SCOOP && ms > KIT_MENU_SCOOP_MAX_MS - 1000u)   /* the kick-out comes at most */
        ms = KIT_MENU_SCOOP_MAX_MS - 1000u;                                    /* KIT_MENU_SCOOP_MAX_MS after it settled */
    m->ms = ms;
    m->at = m->dflt;
    m->top = kit_menu_top(m->at, 0, m->n, m->rows > 0 ? m->rows : KIT_MENU_ROWS);
    m->fresh = 0;
    m->lane = 0;
    m->t0 = pm_ms();
    m->open = 1;
    m->film = kit_menu_waits(m);             /* PAD-1464: under the game's start film it waits (kit_menu_tick) */
    k = m->film ? 0 : kit_menu_hide(m, 1);
    pm_log("menu %s: open \"%s\", %d items, on %d, %lu ms, hold %s, buttons %s%s, %d held back from the game", m->node,
           m->head, n, m->at + 1, ms, hold == KIT_MENU_HOLD_SCOOP ? "scoop" : hold == KIT_MENU_HOLD_LANE ? "lane" : "none",
           (m->left && m->right) || m->levels ? "flippers" : "NO FLIPPERS",
           m->first ? kit_menu_action(m) ? " + Action" : "" : kit_menu_action(m) ? " + Action + Start" : " + Start", k);
    if (m->film) pm_log("menu %s: the game's start film is playing - it comes up when the film is over", m->node);
    else if (hold == KIT_MENU_HOLD_SCOOP && !pm_scoop_hold((unsigned)(ms + 1000u)))
        pm_log("menu %s: no scoop hold here (the ball is not held)", m->node);
    return 1;
}

static KIT_UNUSED int kit_menu_is_open(const struct kit_menu *m) { return m->open; }

/* the item it was last picked on (0..n-1), or -1 */
static KIT_UNUSED int kit_menu_taken(const struct kit_menu *m) { return m->taken - 1; }

static KIT_UNUSED void kit_menu_take(struct kit_menu *m, int item, const char *why)
{
    if (!m->open) return;
    m->open = 0;
    m->taken = item + 1;
    m->fresh = 1;
    if (!m->film) {                          /* (waiting for the start film: nothing was held) */
        pm_button_hide(0);
        if (m->hold == KIT_MENU_HOLD_SCOOP) pm_scoop_hold(0);    /* the ball held now goes */
    }
    m->film = 0;
    pm_log("menu %s: picked %d \"%s\" (%s, after %lu ms)", m->node, item + 1,
           item >= 0 && item < m->n ? m->items[item] : "", why, pm_ms() - m->t0);
}

/* close it with nothing taken (the mode ended, the ball drained) */
static KIT_UNUSED void kit_menu_close(struct kit_menu *m)
{
    if (!m->open) return;
    m->open = 0;
    m->fresh = 0;
    if (!m->film) {
        pm_button_hide(0);
        if (m->hold == KIT_MENU_HOLD_SCOOP) pm_scoop_hold(0);
    }
    m->film = 0;
    pm_log("menu %s: closed with no pick", m->node);
}

/* 1 when `shot` (one bit) is a cabinet button's: every button shot's name says "button" (PAD-1403: "Action button",
 * "Left flipper button released", "Both flipper buttons", "Start button held 1 s") */
static KIT_UNUSED int kit_menu_is_button(uint64_t shot)
{
    const char *n = pm_shot_name(shot);
    int i;
    for (i = 0; n && n[i]; i++)
        if (n[i] == 'b' && n[i + 1] == 'u' && n[i + 2] == 't' && n[i + 3] == 't' && n[i + 4] == 'o' && n[i + 5] == 'n')
            return 1;
    return 0;
}

/* from .shot: 1 = the menu took this shot (a button's: its press, release, hold or combo), and the mode is not to act
 * on it */
static KIT_UNUSED int kit_menu_shot(struct kit_menu *m, uint64_t shots)
{
    uint64_t rest, b;
    const char *other = 0;
    char why[80];
    if (!m->open) return 0;
    if (m->film) {                           /* PAD-1464: under the start film the buttons are the game's; a lane */
        for (rest = shots & ~1ull; rest; rest &= rest - 1) {      /* menu's plunge takes the one it opened on */
            b = rest & (~rest + 1);
            if (!kit_menu_is_button(b) && m->hold == KIT_MENU_HOLD_LANE) {
                pm_snprintf(why, sizeof why, "the ball moved on under the game's start film: %s", pm_shot_name(b));
                kit_menu_take(m, m->at, why);
                break;
            }
        }
        return 0;
    }
    if (m->left && (shots & m->left)) {
        m->at = m->at > 0 ? m->at - 1 : m->n - 1;
        return 1;
    }
    if (m->right && (shots & m->right)) {
        m->at = m->at < m->n - 1 ? m->at + 1 : 0;
        return 1;
    }
    if (m->pick && (shots & m->pick)) {
        kit_menu_take(m, m->at, shots & m->action ? "Action" : "Start");
        return 1;
    }
    /* every other bit: a button's (a release, a hold, a combo) is the menu's; a named shot of the port's is the ball
     * (the 0x1 dispatch, "a switch was hit", comes before a button's own shot on some builds, and is neither) */
    for (rest = shots & ~1ull; rest; rest &= rest - 1) {
        b = rest & (~rest + 1);
        if (!other && !kit_menu_is_button(b)) other = pm_shot_name(b);
    }
    if (!other) return (shots & ~1ull) != 0;
    if (m->hold == KIT_MENU_HOLD_LANE) {     /* the plunge: the game goes on with the one shown */
        pm_snprintf(why, sizeof why, "the ball moved on: %s", other);
        kit_menu_take(m, m->at, why);
    }
    return 0;
}

/* PAD-2829: the buttons by pm_input, this step's presses (from kit_menu_tick, when m->levels) */
static KIT_UNUSED void kit_menu_levels(struct kit_menu *m)
{
    const struct pm_input *in = pm_input();
    int step = (int)in->b[PM_BTN_RIGHT].pressed - (int)in->b[PM_BTN_LEFT].pressed;
    m->at = ((m->at + step) % m->n + m->n) % m->n;
    if (in->b[PM_BTN_ACTION].pressed) kit_menu_take(m, m->at, "Action");
    else if (!m->first && in->b[PM_BTN_START].pressed) kit_menu_take(m, m->at, "Start");
}

/* PAD-2829: the ball launched: it was in the shooter lane and has been out of it for KIT_MENU_LAUNCH_MS. A shot says so
 * too, but the first one this game names can be seconds up the playfield */
#define KIT_MENU_LAUNCH_MS 300u
static KIT_UNUSED int kit_menu_launched(struct kit_menu *m)
{
    int in = pm_ball_in_shooter_lane();
    if (in > 0) m->lane = 1;
    else if (in == 0 && m->lane == 1) m->lane = pm_ms() | 2ul;
    return m->lane > 1 && pm_ms() > m->lane && pm_ms() - m->lane >= KIT_MENU_LAUNCH_MS;
}

/* every tick: the item taken since the last tick (0..n-1), once; else -1 */
static KIT_UNUSED int kit_menu_tick(struct kit_menu *m)
{
    int j, want, it;
    long secs;
    char foot[64];
    kit_menu_find(m);
    if (m->open && m->film && pm_in_game()) {
        if (kit_menu_waits(m)) m->t0 = pm_ms();                  /* PAD-1464: its time waits for the film */
        else {
            m->film = 0;
            m->t0 = pm_ms();
            j = kit_menu_hide(m, 1);
            if (m->hold == KIT_MENU_HOLD_SCOOP && !pm_scoop_hold((unsigned)(m->ms + 1000u)))
                pm_log("menu %s: no scoop hold here (the ball is not held)", m->node);
            pm_log("menu %s: the game's start film is over - up now, %lu ms, %d button(s) held back from the game",
                   m->node, m->ms, j);
        }
    }
    if (m->open) {
        if (!pm_in_game()) kit_menu_close(m);
        else if (pm_ms() - m->t0 >= m->ms) kit_menu_take(m, m->at, "its time ran out");
        else if (m->first && kit_menu_launched(m)) kit_menu_take(m, m->at, "the ball was launched");
        else if (!m->film) {
            kit_menu_hide(m, 1);
            if (m->levels) kit_menu_levels(m);
        }
    }
    if (m->found) {
        want = m->open && !m->film;
        if (want != m->up) {
            pm_show(m->panel, want);
            for (j = 0; j < m->rows; j++) pm_show(m->rowg[j], want && j < m->n);
            if (m->footg) pm_show(m->footg, want);
            m->up = want;
            m->shown_at = m->shown_top = m->shown_n = -1;
            m->shown_secs = -1;
            m->shown_head = 0;
        }
        if (m->up) {
            if (m->title && m->shown_head != m->head) {
                pm_set_text(m->title, m->head[0] ? m->head : " ");
                m->shown_head = m->head;
            }
            m->top = kit_menu_top(m->at, m->top, m->n, m->rows);
            if (m->top != m->shown_top || m->n != m->shown_n) {
                for (j = 0; j < m->rows; j++) {
                    it = m->top + j;
                    if (m->roww[j]) pm_set_text(m->roww[j], it < m->n && m->items[it][0] ? m->items[it] : " ");
                    pm_show(m->rowg[j], it < m->n);
                }
                m->shown_top = m->top;
                m->shown_n = m->n;
                m->shown_at = -1;
            }
            if (m->at != m->shown_at) {
                for (j = 0; j < m->rows; j++)
                    if (m->hi[j]) pm_show(m->hi[j], m->top + j == m->at);
                m->shown_at = m->at;
            }
            secs = (long)((m->ms - (pm_ms() - m->t0) + 999u) / 1000u);
            if (m->foot && secs != m->shown_secs && secs >= 0) {
                pm_snprintf(foot, sizeof foot, "FLIPPERS MOVE   %s PICKS   %ld", kit_menu_action(m) ? "ACTION" : m->first ? "LAUNCH" : "START", secs);
                pm_set_text(m->foot, foot);
                m->shown_secs = secs;
            }
        }
    }
    if (m->fresh) {
        m->fresh = 0;
        return m->taken - 1;
    }
    return -1;
}

#endif
