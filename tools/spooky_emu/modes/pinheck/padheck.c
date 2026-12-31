/* padheck.c - the custom-mode runtime for Spooky's pinHeck games (PAD-1422;
 * docs/plans/spooky_modes.md, tools/spooky_emu/modes/pinheck/hooks.py).
 *
 * MIPS32 (PIC32MX795) code linked into the free flash after a game's program, per build
 * (build.sh: the GAME_* symbols are that build's hook table).  The game calls pad_entry()
 * where it called its houseKeeping() once a millisecond; pad_entry runs houseKeeping and then
 * the modes.  The modes are data the build put after this code (struct pad_data at
 * PAD_DATA), the same keys as every other Spooky runtime:
 *
 *   start / start_count   the switches that start a mode and how many hits it takes
 *   shots / points        the switches that score while it runs, and what each scores
 *   seconds               how long it runs (0: until the ball ends)
 *   complete / complete_points   shots that complete it, and the bonus for that
 *   sound_start/_shot/_complete/_end   the game's own sounds (SFX/_F?/xxx.wav)
 *   panel                 middle / bottom / top / none: the mode's title, its total and its
 *                         time left on the DMD's text layer
 *
 * and (PAD-1469, JJP parity) the start rules, lamps, coils and balls:
 *
 *   start_on              ball_start, first_ball, last_ball, valid_playfield, ball_saved,
 *                         extra_ball, multiball_end: read off the game's own state every ms
 *   start_score / start_combo + combo_seconds / start_once / start_count_reset
 *   lamps / lamp_color / lamp_blink   the game's lamp table, written after its houseKeeping
 *                         filled it (that ms's value), so the lamp shows ours while the mode runs
 *   coil_start/_shot/_complete, coil_hold + coil_hold_on   the game's fireCoil; a hold is short
 *                         pulses on power of every 32 steps, and never over a coil the game drives
 *   multiball / multiball_on / add_ball / ball_save   the game's own ball queue (it loads and
 *                         launches them, and ends the ball only once every ball is home) and its
 *                         ball-save timer
 *
 * A mode ends on time, on completion, when the ball ends (drain or tilt) and when the game
 * ends; start counts reset at every new game.  What the runtime does goes to the game's own
 * serial monitor (UART1, 115200) as "[pad] ..." lines.
 *
 * No C library and no start-up code: nothing but the game's own functions, the bytes in
 * PAD_DATA, and the runtime's variables in RAM the game never writes (GAME_ram).
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

/* ------------------------------------------------------------------ the game (build.sh) */
extern void GAME_tick_target(void *self);
/* AddScore(points, flag): flag 0 is the plain award (Domino's and Rob Zombie read it: 1 takes
   another scoring path; Jetsons' ignores it) */
extern void GAME_add_score(u32 points, int flag);
extern void GAME_play_sfx(void *self, int channel, int folder, int clip0, int clip1, int priority);
#ifdef TEXT_ABI_AMH
/* AMH's text (Domino's, Rob Zombie; PAD-1423): text(this, line, s), packet 0x0F, byte 0 the
   line, up to 13 characters; no text layer to show or hide - the game's next video clears it */
extern void GAME_text_str(void *self, int line, const char *s);
#define TEXT_MAX 13
#else
extern void GAME_text_str(void *self, int zero, int column, int line, const char *s, int colour);
extern void GAME_text_show(void *self, int which, int on);
#define TEXT_MAX 32
#endif
extern void GAME_link_send(void *self, int cmd);
extern u8 GAME_this[];
extern volatile u8 GAME_data_out[16];
extern volatile u8 GAME_switch_ram[8];
extern volatile u32 GAME_millis;
extern volatile u8 GAME_hold_status;            /* PAD-2487: hooks.py's hold */
extern volatile u32 GAME_score_array[5];
extern volatile u8 GAME_player, GAME_ball, GAME_ball_active, GAME_tilt, GAME_phase;
/* PAD-1469: the game's balls, coils and lamps (hooks.py) */
extern void GAME_coil_fire(void *self, int coil, int time);
extern volatile u32 GAME_coil_busy[24];     /* fireCoil's off times: non-zero while a coil is on */
extern volatile u8 GAME_lamp_ram[64];        /* 0..8 a lamp, refilled by houseKeeping every ms */
extern volatile u32 GAME_save_timer;         /* the ball save, ms left */
extern volatile u32 GAME_load_timer;         /* non-zero from a ball's load until it is in the lane */
extern volatile u16 GAME_cabinet;     /* PAD-2493: the cabinet buttons, a bit each, 1 = pressed */
extern volatile u16 GAME_ball_queue;         /* balls the game still has to load and launch */
#ifdef PLUNGE_POWER
extern volatile u16 GAME_plunge_power;       /* PAD-2367: the operator's plunger strength */
#endif
extern volatile u8 GAME_extra_balls;         /* extra balls the player has waiting */
extern volatile u8 GAME_ball_limit;          /* the balls-per-game setting + 1 */
extern volatile u8 GAME_players;             /* PAD-2137: the players in this game (1..4) */

#define U1STA (*(volatile u32 *)0xBF806010)
#define U1TXREG (*(volatile u32 *)0xBF806020)

/* ------------------------------------------------------------------ the modes (the build) */
#define MAX_MODES 24
#define PANEL_NONE 0
#define PANEL_MIDDLE 1
#define PANEL_BOTTOM 2
#define PANEL_TOP 3

/* start_on bits */
#define EV_BALL_START 1
#define EV_FIRST_BALL 2
#define EV_LAST_BALL 4
#define EV_VALID_PLAYFIELD 8
#define EV_BALL_SAVED 16
#define EV_EXTRA_BALL 32
#define EV_MULTIBALL_END 64
/* pad_mode.flags */
#define F_RESET_BALL 1          /* start_count_reset = ball */
#define F_ONCE_BALL 2           /* start_once = ball */
#define F_ONCE_GAME 4           /* start_once = game */
#define HOLD_ON_SHOTS 0
#define HOLD_ON_START 1
#define HOLD_ON_SWITCHES 2
#define NO_COIL 0xFF
/* pad_mode.rules (PAD-2367): with RULE_LAST_BALL a multiball plays on to the last ball */
#define RULE_LAST_BALL 4
#define RULE_LAUNCH 8           /* a multiball mode's ball left in the shooter lane is launched */
#define RULE_QUIET 16           /* game_sounds = none */
#define PAD_GM_HOLD 8            /* where gm_hold is in struct run */
#define RULE_GM_END 32          /* PAD-2487: game_modes = end; neither bit: hold */
#define RULE_GM_IGNORE 64       /* game_modes = ignore */
/* pad_mode.placed (PAD-2367): the texts have places of their own; the timer is apart from the total */
#define PLACED_ANY 1
#define PLACED_TIMER 2

#define ENDS_CLOCK 1            /* pad_mode.ends_on (PAD-2493) */
#define ENDS_EVENT 2

struct pad_mode {               /* 384 bytes, written by pinheck.py (pack_mode) */
    char title[16];             /* the panel's title, NUL-padded */
    u8 start[8], shots[8];      /* switch bitmaps, as GAME_switch_ram */
    u16 start_count, seconds, complete;
    u8 panel, flags;
    u32 points, complete_points;
    char sound[4][4];           /* start, shot, complete, end: 3 letters + NUL, "" none */
    /* PAD-1469 */
    u8 lamps[8];                /* lamp bitmap (lamp n: bit n & 7 of byte n >> 3) */
    u8 multiball_on[8], add_ball[8], hold_on[8];    /* switch bitmaps */
    u32 start_score;
    u8 start_on, lamp_level, lamp_blink, combo_n;   /* EV_ bits; 0..8; flashes a second */
    u8 combo[6];                /* start_combo's switches, in order */
    u8 combo_seconds, mb_balls; /* multiball: balls in play (0 none) */
    u8 mb_save, add_times, ball_save, hold_mode;    /* seconds; add_ball times; seconds; HOLD_ON_ */
    u8 coil[3], coil_t[3];      /* coil_start / _shot / _complete: coil (NO_COIL none), fireCoil time */
    u8 hold_coil, hold_power;   /* coil_hold: coil (NO_COIL none), on steps of 32 */
    u16 hold_ms;
    u8 place[2];                /* PAD-2367: the title, the total: line (0-7) << 5 | middle column */
    /* PAD-1508: Spike 2's rules (tools/jjp_emu/MODES.md "Spike 2's rules") */
    u8 end_shots[8];            /* switch bitmap: a hit ends the mode */
    u8 rules, shot_every, start_max, cooldown;      /* RULE_ bits; every Nth shot sound; starts a game; s */
    u8 pattern, needs, sp_n, also_n;                /* PAT_; 1 + the mode of ours it needs (0 none) */
    u8 at_n, inside, place_t, placed;              /* place_t: as place, the timer; placed: PLACED_;
                                                      inside: 1 + the mode of ours it runs inside (0 none) */
    struct { u8 sw[8]; u32 points; } sp[8];         /* shot_points: these switches pay these points */
    struct { u8 sw[8]; u8 count, pad[3]; } also[3]; /* start_also: these switches, this many hits */
    struct { u16 secs; char sound[4]; u8 pad[2]; } at[8];   /* sound_at: at this many seconds left */
    u8 start_at[8];                                /* PAD-2367: an earned start waits for a ball on one of these */
    /* PAD-2493 */
    u8 ends_on, ends_ev, shot_level, shot_pat;      /* 0 drain, ENDS_; the EV_ bit; light_shots: 0..8, PAT_ */
    u8 shot_lamps[8];                              /* the lamps of the shots that score */
    u8 select, pad2[3];                            /* starts_on = select */
    char select_title[16];                         /* the mode list's title */
};
typedef char pad_mode_is_384[sizeof(struct pad_mode) == 384 ? 1 : -1];
#define RULE_RISING 1           /* points_ladder = rising */
#define RULE_NEEDS_BALL 2       /* start_needs ... ball (else game) */
#define PAT_AUTO 0              /* lamp_pattern: blink at lamp_blink, solid at 0 (before PAD-1508) */
#define PAT_SOLID 1
#define PAT_BLINK 2
#define PAT_PULSE 3
#define PAT_CHASE 4

struct pad_data {
    u32 magic;                  /* 'PHM2' */
    u8 count, off, lane, scale; /* the shooter lane switch; ms per fireCoil time unit */
    u8 trough[8];               /* the trough switches (and any ball locks beside them) */
    u8 coil_ok[24];             /* per coil: 1 a mode may pulse it, 2 a mode may hold it */
    u8 coil_own[24];            /* its own pulse, in fireCoil time units (an asked one is shorter) */
    u8 lamp_max, balls, pad1, plunge;   /* balls: the game's balls (0: not known); plunge: the launch coil (0xFF none) */
    char names[MAX_MODES][20];  /* the .mode file names, for the log */
    struct pad_mode mode[MAX_MODES];
};

#define DATA_MAGIC 0x344D4850u  /* "PHM4" (PAD-2493: 384-byte modes) */
extern const struct pad_data PAD_DATA;

/* PAD-2130: title.cfg's handicap and difficulty, worked out by the build (pinheck.py pack_levels) for
   each mode and each player up; only there when one of them is on, right after struct pad_data (the
   blocks section after it) */
#define LV_MAGIC 0x314C4850u    /* "PHL1" */
struct pad_lrow { u16 seconds, complete, start_count; u8 ball_save, mb_save; };
struct pad_levels {
    u32 magic;
    signed char hc[4];          /* each player's handicap, -3..3 (0 with handicap off) */
    u8 df, pad[3];              /* the difficulty, 0 Very Easy .. 4 Extra Hard (2 Medium with it off) */
    u8 scaled[MAX_MODES];       /* 0: use_handicap = no (its rows are the file's values) */
    struct pad_lrow row[MAX_MODES][4];  /* the mode's values for players 1..4 */
};
typedef char pad_levels_is_804[sizeof(struct pad_levels) == 804 ? 1 : -1];

/* PAD-2496: title.cfg's awards, characters and the handicap's change to the game's own ball save, worked out by the
   build (pinheck.py pack_cards); only there when one of them is on, after the levels */
#define CARDS_MAGIC 0x31524850u /* "PHR1" */
enum { AW_SCORE, AW_MODE_POINTS, AW_WON, AW_STARTED, AW_BALL };
enum { AB_NONE, AB_TIME, AB_SHOTS, AB_POINTS, AB_MODE_SAVE, AB_SAVE };
struct pad_award { char words[28]; u8 kind, pad[3]; };
struct pad_character { char name[17], line[23]; u8 ability, pad[3]; };
struct pad_cards {
    u32 magic, plain;           /* the modes with use_handicap = no, by bit */
    u8 awards, chars, pad[2];
    signed char saves[4];       /* seconds more or less for players 1..4, by their handicap */
    struct pad_award award[5];
    struct pad_character ch[8];
};
typedef char pad_cards_is_528[sizeof(struct pad_cards) == 528 ? 1 : -1];

/* ------------------------------------------------------------------ our variables */
#define SND_ENTS 48             /* PAD-2134: game sounds with a sound of the person's (pinheck.py SND_ENTS) */
#define SEL_MAX 12              /* PAD-2493: modes on the list at most */
#define SND_RECENT 5            /* the jukebox: none of the last five songs again */
struct run {
    u32 magic, last_ms;
    u8 gm_hold, gm_ours, gm_seen, gm_told; /* PAD-2487: 0xEE while a mode of ours holds the game's own off (at
                                       PAD_GM_HOLD: pad_mode_read); we cleared the game's "may start" byte */
    u8 prev[8];
    u8 live, active, player, ball, tilted, shown, drawn_lines;
    u32 drawn_ms, drawn_key;
    /* PAD-1469: what the game did, read every ms */
    u8 played, base, inplay, multi, prev_extra, ev_pending, valid_done, pad0;
    u32 prev_save, multi_since, our_save_until, single_since;
    /* the coils: when each fired last, its pulses this minute, and the one hold */
    u32 coil_last[24], minute_at;
    u8 coil_count[24];
    u8 hold_coil, hold_owner, hold_t, holds_this_minute;
    u32 hold_until, hold_next, hold_period, hold_ended[24];
    struct {
        u8 running, combo_i, score_done, once, mb, added, want, came;
        u16 hits, made;
        u32 total, ends_at, combo_ms, mb_until, one_since, save_until, game_save_until;
        u8 runs, at_done, got[3], pad;             /* PAD-1508: starts this game, sound_at, start_also */
        u8 told;                                    /* last_ball said how it goes on */
        u8 carry;                                   /* PAD-2493: running on between balls: its player, 0 not */
        u32 ended_at;                               /* when it last ended (cooldown), 0: not this game */
    } m[MAX_MODES];
    /* PAD-2137: co-op play and teams, the style title.cfg's coop packs in PAD_DATA.pad1 (no menu here) */
    u8 co, co_n, co_side, co_show;  /* this game's style (0 off, 1 co-op, 2 teams); its players; the side
                                       whose progress m[] holds; on the text: 1 the team score, 2 the result */
    u8 co_res, co_new, co_l2, co_seen;  /* the result: 1 co-op, 2 team 1 wins, 3 team 2 wins, 4 a tie;
                                           a new co-op record; text line 2 is ours; this ball's team
                                           score was shown */
    u32 co_until, co_a, co_b;       /* the text's end; the totals shown (co-op: a; teams: a and b) */
    u32 co_best[3];                 /* the best co-op total for 2, 3 and 4 players: RAM only, kept until
                                       the power goes off (a pinHeck game has no file system) */
    struct { u32 ended_at; u16 hits; u8 once, runs, got[3], combo_i; } co_other[MAX_MODES];
                                    /* teams: the other side's progress, swapped in at its turn */
    struct {                        /* PAD-2134 (padsounds.c): each sound's turn, its last pick, the jukebox's
                                       last songs, the shots' switches as last seen */
        u32 rng;
        u8 prev[8], turn[SND_ENTS], last[SND_ENTS], recent[SND_RECENT], seen;
    } snd;
    u8 pend[MAX_MODES];             /* PAD-2367: the side whose earned start waits for start_at, 0 none */
    u8 drawn_to;                    /* the last line the panel uses */
    u8 own_snd, lane_n;             /* PAD-2367: the sound going out is a mode's; launches tried */
    u32 quiet, lane_next;           /* the modes whose run has the game's sounds off, a bit each; when the ball in
                                       the shooter lane is launched next (0: none there) */
    /* PAD-2493 */
    u32 sel_want, sel_until;        /* starts just earned for the mode list, a bit each; the open list's end */
    u8 sel_n, sel_i, sel_mode[SEL_MAX];     /* the list (sel_n 0: not up), the highlighted one */
    u16 sel_prev;                   /* the cabinet buttons a tick ago */
};

/* PAD-2489 (padcaptions.c): the callout whose words are up. Kept behind padcode.c's mark, in the bytes between it and
 * the modes' own variables (pinheck.py CODE_RAM), as struct run has no room left. */
struct cap_run {
    const u8 *page;                 /* the page shown, of the pages left (0: none up) */
    const struct cap_ent *next;     /* the callout queued behind it */
    u32 at, sent;                   /* when the callout began; when the page was last drawn, 0 not yet */
    u8 pages, line, shown, pad;     /* line: the first line they are on + 1, 0 none; shown: the page's letters up */
};
#define CAP (*(struct cap_run *)0xA0010840u)

/* PAD-2496 (padcards.c), by player from 0: behind the callouts' words, before the modes' own variables */
struct card_run {
    u32 score[4], points[4], at;    /* the score, the modes' points; when the ball came in play, 0 not */
    u16 longest[4];                 /* the longest ball, seconds */
    u8 won[4], started[4], pick[4]; /* modes; the character's number from 1, 0 none */
    u8 card, up, over, saved;       /* the awards shown; whose ball; it was in play; its save is done */
    u8 list, pad[3];                /* the player the list is up for, 0: it is the list of modes */
};
#define CARDS (*(struct card_run *)0xA0010880u)
typedef char card_run_fits[sizeof(struct card_run) <= 0x80 ? 1 : -1];

#define RUN_MAGIC 0x32444150u   /* "PAD2" */
extern struct run PAD_RUN;
#define R PAD_RUN
#define D PAD_DATA

/* ------------------------------------------------------------------ the log (UART1) */
static void out(char c)
{
    int n = 20000;
    while ((U1STA & (1u << 9)) && --n)     /* UTXBF: the transmit buffer is full */
        ;
    U1TXREG = (u8)c;
}

static void say(const char *s)
{
    while (*s)
        out(*s++);
}

static char *put_num(char *p, u32 v)
{
    char t[11];
    int n = 0;
    do {
        t[n++] = '0' + v % 10;
        v /= 10;
    } while (v);
    while (n)
        *p++ = t[--n];
    *p = 0;
    return p;
}

static char *put_str(char *p, const char *s, int max)
{
    while (*s && max--)
        *p++ = *s++;
    *p = 0;
    return p;
}

/* "[pad] <mode>: <what> <n>\r\n" */
static void log3(int i, const char *what, int has_n, u32 n, const char *tail)
{
    char b[160], *p = b;
    p = put_str(p, "[pad] ", 8);
    if (i >= 0)
        p = put_str(put_str(p, D.names[i], 20), ": ", 2);
    p = put_str(p, what, 48);
    if (has_n)
        p = put_num(p, n);
    if (tail)
        p = put_str(p, tail, 48);
    put_str(p, "\r\n", 2);
    say(b);
}

/* ------------------------------------------------------------------ handicap and difficulty (PAD-2130) */
static u32 after_data(void)
{
    u32 at = (u32)&PAD_DATA + sizeof(struct pad_data);
    __asm__("" : "+r"(at));                         /* past PAD_DATA on purpose: the sections after it */
    return at;
}

static const struct pad_levels *levels(void)
{
    u32 at = after_data();
    return D.magic == DATA_MAGIC && *(const u32 *)at == LV_MAGIC ? (const struct pad_levels *)at : 0;
}

/* the awards, characters and ball save changes (PAD-2496): after the levels, when there are any */
static const struct pad_cards *cards(void)
{
    u32 at = after_data() + (levels() ? sizeof(struct pad_levels) : 0);
    return D.magic == DATA_MAGIC && *(const u32 *)at == CARDS_MAGIC ? (const struct pad_cards *)at : 0;
}

/* where the callouts' words start (PAD-2489): after those and the sounds (PAD-2134) when there are any */
#define CAP_MAGIC 0x31544850u   /* "PHT1" */
static u32 cap_section(void)
{
    u32 at = after_data() + (levels() ? sizeof(struct pad_levels) : 0) + (cards() ? sizeof(struct pad_cards) : 0);
    return at + (D.magic == DATA_MAGIC && *(const u32 *)at == 0x31534850u /* "PHS1" */ ? ((const u32 *)at)[1] : 0);
}

/* the code section (PAD-2495): after the words, when there are any */
static u32 pc_section(void)
{
    u32 at = cap_section();
    return at + (D.magic == DATA_MAGIC && *(const u32 *)at == CAP_MAGIC ? ((const u32 *)at)[1] : 0);
}

/* and the blocks section: after the code, when there is any */
static u32 blk_section(void)
{
    u32 at = pc_section();
    return at + (D.magic == DATA_MAGIC && *(const u32 *)at == 0x31434850u /* "PHC1" */ ? ((const u32 *)at)[1] : 0);
}

static int player_up(void)
{
    int p = GAME_player;
    return p >= 1 && p <= 4 ? p - 1 : 0;
}

static const struct pad_lrow *lrow(int i)
{
    const struct pad_levels *l = levels();
    return l ? &l->row[i][player_up()] : 0;
}

/* PAD-2496: player q's (from 0) character in this co-op or teams game, or 0; what the player up's does */
static const struct pad_character *character(int q)
{
    const struct pad_cards *c = cards();
    return c && R.co && CARDS.pick[q] ? &c->ch[CARDS.pick[q] - 1] : 0;
}

static int ability(void)
{
    const struct pad_character *c = character(player_up());
    return c ? c->ability : AB_NONE;
}

/* n at pct of a hundred for the ability ab, rounded, at least 1; not for a mode with use_handicap = no */
static u32 cd_scale(int i, u32 n, int ab, u32 pct)
{
    if (!n || ability() != ab || (cards()->plain >> i & 1))
        return n;
    n = (n * pct + 50) / 100;
    return n ? n : 1;
}

/* mode i's values for the player up (the file's with no levels) */
static u32 m_seconds(int i) { const struct pad_lrow *r = lrow(i); return cd_scale(i, r ? r->seconds : D.mode[i].seconds, AB_TIME, 125); }
static u32 m_complete(int i) { const struct pad_lrow *r = lrow(i); return cd_scale(i, r ? r->complete : D.mode[i].complete, AB_SHOTS, 75); }
static u32 m_ball_save(int i)
{
    const struct pad_lrow *r = lrow(i);
    u32 n = r ? r->ball_save : D.mode[i].ball_save;
    return n < 10 && ability() == AB_MODE_SAVE ? 10 : n;
}
static u32 m_mb_save(int i) { const struct pad_lrow *r = lrow(i); return r ? r->mb_save : D.mode[i].mb_save; }
static u32 m_need(int i)
{
    const struct pad_lrow *r = lrow(i);
    u32 n = r ? r->start_count : D.mode[i].start_count;
    return n > 1 ? cd_scale(i, n, AB_SHOTS, 75) : 1;
}

static char *put_was(char *p, const char *what, u32 v, const char *unit, u32 base)
{
    p = put_num(put_str(p, what, 24), v);
    p = put_num(put_str(put_str(p, unit, 4), " (", 2), base);
    return put_str(p, ")", 1);
}

/* '[pad] "<mode>": player N handicap +X, difficulty D: S s (file), shots to finish ...', as P-ROC's */
static void log_levels(int i)
{
    static const char *const df_name[5] = {"Very Easy", "Easy", "Medium", "Hard", "Extra Hard"};
    const struct pad_levels *l = levels();
    const struct pad_mode *m = &D.mode[i];
    char b[256], *p = b;
    int h, d;
    if (!l || !l->scaled[i])
        return;
    h = l->hc[player_up()];
    d = l->df < 5 ? l->df : 2;
    p = put_str(put_str(put_str(p, "[pad] \"", 8), D.names[i], 20), "\": player ", 12);
    p = put_str(put_num(p, (u32)player_up() + 1), " handicap ", 10);
    *p++ = h < 0 ? '-' : '+';
    p = put_num(p, (u32)(h < 0 ? -h : h));
    p = put_str(put_str(put_str(p, ", difficulty ", 13), df_name[d], 10), ": ", 2);
    p = put_was(p, "", m_seconds(i), " s", m->seconds);
    p = put_was(p, ", shots to finish ", m_complete(i), "", m->complete);
    p = put_was(p, ", starts ", m_need(i), "", m->start_count);
    p = put_was(p, ", ball save ", m_ball_save(i), " s", m->ball_save);
    p = put_was(p, ", multiball save ", m_mb_save(i), " s", m->mb_save);
    put_str(p, "\r\n", 2);
    say(b);
}

/* ------------------------------------------------------------------ the game's sound */
static void quiet_set(int i, int on)
{
    R.quiet = on ? R.quiet | 1u << i : R.quiet & ~(1u << i);
}

static void own_sfx(const char *s)                  /* a sound of ours: game_sounds = none lets it by */
{
    R.own_snd = 1;
    GAME_play_sfx(GAME_this, 1, s[0], s[1], s[2], 255);
    R.own_snd = 0;
}

static void sound_named(int i, const char *key, const char *s)
{
    if (!s[0])
        return;
    own_sfx(s);
    log3(i, key, 0, 0, s);
}

static void sound(int i, int which)
{
    const char *s = D.mode[i].sound[which];
    static const char *const key[4] = {"sound_start ", "sound_shot ", "sound_complete ", "sound_end "};
    if (!s[0])
        return;
    own_sfx(s);
    log3(i, key[which], 0, 0, s);
}

/* ------------------------------------------------------------------ the panel */
static void text_line_clear(int line)
{
#ifdef TEXT_ABI_AMH
    GAME_text_str(GAME_this, line, "");
#else
    int k;
    GAME_data_out[0] = (u8)line;
    for (k = 1; k < 9; k++)
        GAME_data_out[k] = 0xFF;
    for (; k < 15; k++)
        GAME_data_out[k] = 0;
    GAME_link_send(GAME_this, 6);
#endif
}

static int len_of(const char *s, int max)
{
    int n = 0;
    while (n < max && s[n])
        n++;
    return n;
}

/* modes made of blocks (PAD-2039): padblocks.c, #included after the mode logic */
static void blk_started(int i);
static void blk_ended(int i, const char *why);
static void blk_any_shot(int i, int sw);
static int pc_shot(int i, int sw);              /* a mode's own code (PAD-2495): padcode.c */
static void pc_idle(int i, int sw);
static void blk_switch(int sw, u32 ran, u32 now);
static void blk_ball_end(void);
static void blk_ball_start(void);
static void blk_saved(void);
static void blk_game_start(void);
static void blk_tick(u32 now);
static void blk_lamps(void);
static void blk_load(void);
static int blk_panel_on(int i);
static int blk_prog(int i, int *v);
static void blk_title(int i, const char **s, int *n);
static int screen_line(char *out, const char *s);
#ifdef TEXT_ABI_AMH
static int blk_page(int i, u32 now, const char **a, const char **b2);
#else
static int blk_extras(int i, const char **s);
static void blk_extra_lines(u8 mask);
#endif
static void blk_unextra(void);

/* PAD-2489: padcaptions.c */
static void cap_sent(volatile const u8 *p, int queued);
static int cap_busy(void);
static void cap_tick(u32 now);

static void centred(int line, const char *s, int n)
{
    char b[33];
    int k;
    if (n > TEXT_MAX)
        n = TEXT_MAX;
    for (k = 0; k < n; k++)
        b[k] = s[k];
    b[n] = 0;
#ifdef TEXT_ABI_AMH
    GAME_text_str(GAME_this, line, b);          /* the Propeller centres the line */
#else
    GAME_text_str(GAME_this, 0, (32 - n) / 2, line, b, 255);
#endif
}

#ifndef TEXT_ABI_AMH
static char *put_grouped(char *p, u32 v)
{
    char t[16];
    int n = 0, k = 0;
    do {
        if (k && k % 3 == 0)
            t[n++] = ',';
        t[n++] = '0' + v % 10;
        v /= 10;
        k++;
    } while (v);
    while (n)
        *p++ = t[--n];
    *p = 0;
    return p;
}
#endif

static int first_line(int panel)
{
#ifdef TEXT_ABI_AMH
    (void)panel;
    return 0;           /* lines 0 and 1: the game's own two-line messages; 6 is its ticker */
#else
    return panel == PANEL_TOP ? 0 : panel == PANEL_BOTTOM ? 6 : 3;
#endif
}

static void undraw(void)
{
    blk_unextra();
    if (!R.drawn_lines)
        return;
    CAP.sent = 0;                                 /* PAD-2489: the words drawn again, over what goes here */
    text_line_clear(R.drawn_lines - 1);
    text_line_clear(R.drawn_lines);
#ifndef TEXT_ABI_AMH
    {
        int k;                                      /* PAD-2367: a placed panel can be up to 8 lines */
        for (k = R.drawn_lines + 1; k <= R.drawn_to; k++)
            text_line_clear(k);
        R.drawn_to = 0;
    }
#endif
#ifndef TEXT_ABI_AMH
    if (!cap_busy())
        GAME_text_show(GAME_this, 3, 0);
#endif
    if (R.co_l2) {
        text_line_clear(2);                         /* PAD-2137: the result's third line */
        R.co_l2 = 0;
    }
    R.drawn_lines = 0;
}

static int co_text(u32 now);
static void sel_text(u32 now);
static void sel_consider(u32 now);

#ifndef TEXT_ABI_AMH
/* PAD-2367: s with its middle at column c of a line that was cleared */
static void put_at(int line, int c, const char *s, int n)
{
    int x = c - n / 2;
    if (x + n > TEXT_MAX)
        x = TEXT_MAX - n;
    if (x < 0)
        x = 0;
    GAME_text_str(GAME_this, 0, x, line, s, 255);
}
#endif

static void draw(u32 now)
{
    int i = R.shown;
    const struct pad_mode *m;
    char b[40], *p = b, t1[TEXT_MAX + 1];
    const char *title;
    int line, tn, v;
    u32 shown;
#ifndef TEXT_ABI_AMH
    const char *x[3];
    char e[TEXT_MAX + 1];
    int nx, xl, k, lt, lv, ld, lo, hi, vn;          /* PAD-2367: the texts' lines, the panel's first and last */
    u8 mask = 0;
#endif
    if (R.sel_n) {
        sel_text(now);                              /* PAD-2493: the list of modes */
        return;
    }
#ifdef TEXT_ABI_AMH
    if (cap_busy())
        return;                                     /* PAD-2489: the words have the two lines till they are over */
#endif
    if (i == 0xFF || !R.m[i].running || R.m[i].carry || D.mode[i].panel == PANEL_NONE || !blk_panel_on(i)) {
        if (R.co_show && co_text(now))
            return;                                 /* PAD-2137: the team score or the result */
        undraw();
        return;
    }
    if (R.co_l2)
        undraw();
    m = &D.mode[i];
    line = first_line(m->panel);
#ifndef TEXT_ABI_AMH
    lt = line, lv = ld = line + 1;
    if (m->placed & PLACED_ANY) {
        lt = m->place[0] >> 5;
        lv = m->place[1] >> 5;
        ld = m->placed & PLACED_TIMER ? m->place_t >> 5 : lv;
    }
    lo = lt < lv ? lt : lv;
    lo = ld < lo ? ld : lo;
    hi = lt > lv ? lt : lv;
    hi = ld > hi ? ld : hi;
    if (m->placed & PLACED_ANY)
        line = lo;
    if (R.drawn_lines && R.drawn_lines == line + 1 && R.drawn_to != hi)
        undraw();
#endif
    if (R.drawn_lines && R.drawn_lines != line + 1)
        undraw();
    title = m->title;
    tn = len_of(m->title, 16);
    blk_title(i, &title, &tn);                      /* a blocks mode's own title */
    if (title != m->title) {
        tn = screen_line(t1, title);
        title = t1;
    }
    shown = R.m[i].total;
    if (blk_prog(i, &v)) {                          /* what its blocks show in place of the total */
        if (v < 0)
            *p++ = '-';
        shown = v < 0 ? 0u - (u32)v : (u32)v;
    }
#ifdef TEXT_ABI_AMH
    p = put_num(p, shown);                        /* 13 characters: "1000000 0:30" */
#else
    p = put_grouped(p, shown);
    vn = (int)(p - b);
#endif
    if (m->seconds || R.m[i].ends_at) {
        u32 left = R.m[i].ends_at > now ? (R.m[i].ends_at - now + 999) / 1000 : 0;
#ifdef TEXT_ABI_AMH
        p = put_str(p, " ", 1);
#else
        p = put_str(p, "  ", 2);
#endif
        p = put_num(p, left / 60);
        *p++ = ':';
        *p++ = '0' + (left % 60) / 10;
        *p++ = '0' + left % 10;
        *p = 0;
    }
#ifdef TEXT_ABI_AMH
    {
        const char *pa, *pb;                        /* a blocks mode's award, or its lines in turn */
        if (blk_page(i, now, &pa, &pb)) {
            tn = screen_line(t1, pa);
            title = t1;
            p = b + screen_line(b, pb);
        }
    }
#else
    nx = blk_extras(i, x);                          /* a blocks mode's own lines, beside the panel */
    xl = hi + 3 <= 7 ? hi + 1 : lo - 3 >= 0 ? lo - 3 : 5;
#endif
    {
        /* send it again only when it changed, or once a second (the game may have hidden the
           text layer for one of its own screens meanwhile) */
        u32 key = (u32)i * 2654435761u, k;
        for (k = 0; b + k < p; k++)
            key = key * 31 + (u8)b[k];
        if (title != m->title)
            for (k = 0; title[k]; k++)
                key = key * 31 + (u8)title[k];
#ifndef TEXT_ABI_AMH
        for (v = 0; v < nx; v++)
            for (k = 0, key = key * 37 + 1; x[v][k]; k++)
                key = key * 31 + (u8)x[v][k];
#endif
        if (R.drawn_lines == line + 1 && key == R.drawn_key && now - R.drawn_ms < 1000)
            return;
        R.drawn_key = key;
    }
#ifndef TEXT_ABI_AMH
    GAME_text_show(GAME_this, 3, 1);
#endif
    R.drawn_lines = line + 1;
#ifndef TEXT_ABI_AMH
    R.drawn_to = (u8)hi;
    if (m->placed & PLACED_ANY) {                   /* PAD-2367: each text on its own line and column */
        const char *time = b + (vn + 2 < (int)(p - b) ? vn + 2 : (int)(p - b));
        int dn = (int)(p - time);
        for (k = lo; k <= hi; k++)
            text_line_clear(k);
        put_at(lt, m->place[0] & 31, title, tn);
        if (m->placed & PLACED_TIMER) {
            put_at(ld, m->place_t & 31, time, dn);
            b[vn] = 0;
            put_at(lv, m->place[1] & 31, b, vn);
        } else {
            put_at(lv, m->place[1] & 31, b, (int)(p - b));
        }
    } else {
#endif
#ifndef TEXT_ABI_AMH
    text_line_clear(line);              /* AMH's text replaces its line: no clear first */
#endif
    centred(line, title, tn);
#ifndef TEXT_ABI_AMH
    text_line_clear(line + 1);
#endif
    centred(line + 1, b, (int)(p - b));
#ifndef TEXT_ABI_AMH
    }
    for (k = 0; k < nx; k++) {
        int n = screen_line(e, x[k]);
        text_line_clear(xl + k);
        centred(xl + k, e, n);
        mask |= (u8)(1 << (xl + k));
    }
    blk_extra_lines(mask);
#endif
    R.drawn_ms = now;
}

static void stop(int i, const char *why);

/* ------------------------------------------------------------------ helpers */
static int bit_of(const u8 *map, int n)
{
    return map[n >> 3] & (1 << (n & 7));
}

static int closed(int n)
{
    return GAME_switch_ram[n >> 3] & (1 << (n & 7));
}

static int any_bits(const u8 *map)
{
    int k;
    for (k = 0; k < 8; k++)
        if (map[k])
            return 1;
    return 0;
}

/* "[pad] <mode>: <what><a><tail><b>" */
static void log2n(int i, const char *what, u32 a, const char *tail, u32 b)
{
    char t[40], *p = t;
    p = put_str(p, tail, 24);
    put_num(p, b);
    log3(i, what, 1, a, t);
}

/* ------------------------------------------------------------------ coils (PAD-1469) */
static int coil_may(int c, int need)
{
    return c < 24 && (D.coil_ok[c] & need) && R.live && !GAME_tilt;
}

static void minute(u32 now)
{
    int k;
    if (now - R.minute_at < 60000)
        return;
    R.minute_at = now;
    R.holds_this_minute = 0;
    for (k = 0; k < 24; k++)
        R.coil_count[k] = 0;
}

/* coil_start / coil_shot / coil_complete: one pulse, never longer than the coil's own, 250 ms
   between two of one coil, 20 a minute; not while the game drives it */
static void pulse(int i, int which, u32 now)
{
    static const char *const key[3] = {"coil_start ", "coil_shot ", "coil_complete "};
    const struct pad_mode *m = &D.mode[i];
    int c = m->coil[which], t;
    if (c == NO_COIL)
        return;
    minute(now);
    if (!coil_may(c, 1)) {
        log3(i, key[which], 1, c, " not fired: no ball in play");
        return;
    }
    if (GAME_coil_busy[c]) {
        log3(i, key[which], 1, c, " not fired: the game is driving it");
        return;
    }
    if ((R.coil_last[c] && now - R.coil_last[c] < 250) || R.coil_count[c] >= 20) {
        log3(i, key[which], 1, c, " not fired: too soon");
        return;
    }
    t = m->coil_t[which] && m->coil_t[which] < D.coil_own[c] ? m->coil_t[which] : D.coil_own[c];
    GAME_coil_fire(GAME_this, c, t);
    R.coil_last[c] = now ? now : 1;
    R.coil_count[c]++;
    log2n(i, key[which], c, " pulsed, ms ", (u32)t * D.scale);
}

static void hold_off(const char *why)
{
    int c = R.hold_coil;
    if (c == NO_COIL)
        return;
    R.hold_ended[c] = GAME_millis ? GAME_millis : 1;
    R.hold_coil = NO_COIL;
    log3(R.hold_owner, "coil_hold off ", 1, c, why);
}

/* coil_hold: the coil on for hold_ms, on hold_power of every 32 steps, as short pulses of the
   game's fireCoil (the shortest it gives); 3 s off between two holds of one coil, 6 a minute */
static void hold_on(int i, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    int c = m->hold_coil, p = m->hold_power ? m->hold_power : 8, t;
    if (c == NO_COIL)
        return;
    minute(now);
    if (!coil_may(c, 2)) {
        log3(i, "coil_hold ", 1, c, " not held: no ball in play");
        return;
    }
    if (R.hold_coil != NO_COIL) {
        log3(i, "coil_hold ", 1, c, " not held: a hold is on");
        return;
    }
    if ((R.hold_ended[c] && now - R.hold_ended[c] < 3000) || R.holds_this_minute >= 6) {
        log3(i, "coil_hold ", 1, c, " not held: too soon");
        return;
    }
    if (p > 16)
        p = 16;
    t = D.scale > 1 ? 1 : p;                        /* fireCoil time: one unit, or p ms */
    R.hold_coil = c;
    R.hold_owner = i;
    R.hold_t = t;
    R.hold_period = (u32)t * D.scale * 32 / p;      /* on p of every 32 steps */
    R.hold_until = now + m->hold_ms;
    R.hold_next = now;
    R.holds_this_minute++;
    log2n(i, "coil_hold ", c, " on, ms ", m->hold_ms);
}

static void hold_tick(u32 now)
{
    int c = R.hold_coil;
    if (c == NO_COIL)
        return;
    if (!R.live || GAME_tilt) {
        hold_off(" (the ball ended)");
        return;
    }
    if (!R.m[R.hold_owner].running) {
        hold_off(" (the mode ended)");
        return;
    }
    if (now >= R.hold_until) {
        hold_off(" (its time)");
        return;
    }
    if (now >= R.hold_next) {
        if (!GAME_coil_busy[c])                     /* the game always wins */
            GAME_coil_fire(GAME_this, c, R.hold_t);
        R.hold_next = now + R.hold_period;
    }
}

/* ------------------------------------------------------------------ balls (PAD-1469) */
static int trough_count(void)
{
    int k, n = 0;
    for (k = 0; k < 64; k++)
        if (bit_of(D.trough, k) && closed(k))
            n++;
    return n;
}

/* balls in play: one when the ball first went in, plus every ball that left the trough after */
static void count_balls(u32 now)
{
    int t = trough_count();
    if (!R.live) {
        R.base = 0xFF;
        R.inplay = 0;
        R.multi = 0;
        R.multi_since = 0;
        return;
    }
    if (R.base == 0xFF) {
        if (GAME_phase != 3)
            return;
        R.base = (u8)t;
    }
    R.inplay = t > R.base + 1 ? 0 : (u8)(R.base + 1 - t);
    if (R.inplay >= 2) {
        if (!R.multi_since)
            R.multi_since = now ? now : 1;
        if (now - R.multi_since >= 500)
            R.multi = 1;
        R.single_since = 0;
    } else {
        R.multi_since = 0;
        if (GAME_load_timer || GAME_ball_queue)
            R.single_since = 0;                     /* a drained ball being served back */
        else if (!R.single_since)
            R.single_since = now ? now : 1;
    }
}

/* the game's ball save raised to at least ms (it counts it down, and serves back a ball that
   drains inside it) */
static void save_at_least(u32 ms)
{
    if (GAME_save_timer < ms)
        GAME_save_timer = ms;
}

/* serve balls through the game's own queue until want are in play, inside the mode's save */
static void serve_tick(int i, u32 now)
{
    if (R.m[i].mb != 2 && R.m[i].mb != 3)
        return;                                     /* 3: a blocks multiball (its own ball save) */
    if (R.inplay >= 2)
        R.m[i].came = 1;
    if (now < R.m[i].mb_until) {
        if (R.m[i].mb == 2) {
            save_at_least(R.m[i].mb_until - now);
            if (R.our_save_until < R.m[i].mb_until)
                R.our_save_until = R.m[i].mb_until;
        }
        if (R.base != 0xFF && R.inplay + GAME_ball_queue < R.m[i].want && !GAME_load_timer) {
            GAME_ball_queue = GAME_ball_queue + 1;
            log2n(i, "a ball asked for, in play ", R.inplay, ", want ", R.m[i].want);
        }
    }
    if (!D.mode[i].mb_balls || R.m[i].mb == 3)
        return;                                     /* an add_ball alone: no one-ball-left end */
    if (!R.m[i].came && now >= R.m[i].mb_until + 20000) {
        if (!(D.mode[i].rules & RULE_LAST_BALL)) {
            stop(i, "the balls did not come)");
        } else if (!R.m[i].told) {                    /* PAD-2367 */
            R.m[i].told = 1;
            log3(i, "FAULT - no second ball was served; it plays on", 0, 0, 0);
        }
        return;
    }
    if (R.m[i].came && now >= R.m[i].mb_until + 3000) {
        if (R.inplay <= 1) {
            if (!R.m[i].one_since)
                R.m[i].one_since = now ? now : 1;
            else if (now - R.m[i].one_since >= 2000 && !(D.mode[i].rules & RULE_LAST_BALL))
                stop(i, "one ball left)");
            else if (now - R.m[i].one_since >= 2000 && !R.m[i].told) {    /* PAD-2367: the ball's end ends it */
                R.m[i].told = 1;
                log3(i, "one ball left: it plays on to the last ball", 0, 0, 0);
            }
        } else {
            R.m[i].one_since = 0;
        }
    }
}

static void serve(int i, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    R.m[i].mb = 2;
    R.m[i].want = D.balls && m->mb_balls > D.balls ? D.balls : m->mb_balls;
    R.m[i].mb_until = now + 1000u * m_mb_save(i);
    R.m[i].one_since = 0;
    R.m[i].came = 0;
    if (any_bits(m->multiball_on))
        R.m[i].ends_at = 0;                         /* the balls came: one ball left ends it */
    log2n(i, "multiball, balls ", m->mb_balls, ", ball save s ", m_mb_save(i));
}

/* PAD-2367 auto_launch: a ball half a second in the shooter lane while a multiball mode runs is launched, again every
   2.5 s, every 10 s after four tries (the game launches the ones it serves itself; this is for the one it left) */
static void launch_tick(u32 now)
{
    int i, t, on = 0;
    if (D.plunge >= 24 || D.lane >= 64)
        return;
    for (i = 0; i < D.count; i++)
        if (R.m[i].running && (D.mode[i].rules & RULE_LAUNCH) && R.m[i].mb != 1)
            on = i + 1;
    if (!on || !R.live || GAME_tilt || !(GAME_switch_ram[D.lane >> 3] & (1 << (D.lane & 7)))) {
        R.lane_next = 0;
        R.lane_n = 0;
        return;
    }
    if (!R.lane_next)
        R.lane_next = (now + 500) | 1;
    if ((int)(now - R.lane_next) < 0 || GAME_coil_busy[D.plunge])
        return;
    t = D.coil_own[D.plunge];
#ifdef PLUNGE_POWER
    if (GAME_plunge_power && GAME_plunge_power < 60)
        t = GAME_plunge_power;
#endif
    GAME_coil_fire(GAME_this, D.plunge, t);
    R.lane_n++;
    R.lane_next = (now + (R.lane_n >= 4 ? 10000 : 2500)) | 1;
    if (R.lane_n >= 4)
        R.lane_n = 4;
    log2n(on - 1, "auto_launch: a ball in the shooter lane, pulse ", t, ", try ", R.lane_n);
}

static void add_ball(int i, int sw, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    if (R.m[i].added >= (m->add_times ? m->add_times : 1)) {
        log3(i, "add_ball: no more this run, switch ", 1, sw, 0);
        return;
    }
    if (D.balls && R.inplay + GAME_ball_queue >= D.balls) {
        log3(i, "add_ball: every ball of the game is in play, switch ", 1, sw, 0);
        return;
    }
    R.m[i].added++;
    if (R.m[i].mb != 2) {
        R.m[i].mb = 2;
        R.m[i].want = R.inplay ? R.inplay : 1;
        R.m[i].mb_until = now;
        R.m[i].came = 0;
    }
    R.m[i].want++;
    if (R.m[i].mb_until < now + 2000)
        R.m[i].mb_until = now + 2000;
    log2n(i, "add_ball on switch ", sw, ", balls ", R.m[i].want);
}

/* ------------------------------------------------------------------ the mode logic */
/* PAD-2487: the game's own modes and multiballs. Jetsons and Domino's keep the running one's number in one
   byte (0: none); Rob Zombie keeps a "may a mode start" byte, 0 while one runs (HOLD_ENABLE) - and through the
   skill shot, so there 0 is a mode only once the byte has been 1 on this ball (gm_seen). */
static int game_mode_on(void)
{
#ifdef HOLD_ENABLE
    return !GAME_hold_status && !R.gm_ours && R.gm_seen;
#else
    return GAME_hold_status != 0;
#endif
}

static void gm_set(void)
{
    int i, on = 0;
    for (i = 0; i < D.count; i++)
        if (R.m[i].running && !R.m[i].carry && !(D.mode[i].rules & (RULE_GM_END | RULE_GM_IGNORE)))
            on = 1;
    if (!R.live || !GAME_ball_active)
        on = 0;                             /* the ball is over: the game's own end of ball reads its real state */
    if (!on != !R.gm_hold)
        log3(-1, on ? "the game's own modes and multiballs held off" : "the game's own modes may start again", 0, 0, 0);
    if (!on)
        R.gm_told = 0;
    R.gm_hold = on ? 0xEE : 0;
#ifdef HOLD_ENABLE
    if (R.live && GAME_hold_status)
        R.gm_seen = 1;
    if (on && GAME_hold_status) {
        GAME_hold_status = 0;
        R.gm_ours = 1;
    } else if (!on && R.gm_ours) {
        GAME_hold_status = 1;
        R.gm_ours = 0;
    }
#endif
}

/* a start of the game's own reached its gate: 1 holds it off */
int pad_gate_ask(const char *name);
int pad_gate_ask(const char *name)
{
    if (R.magic != RUN_MAGIC || !R.gm_hold)
        return 0;
    if (R.gm_told != (u8)(((u32)name >> 2) | 0x80))         /* once, not each ms the ball waits there */
        log3(-1, "held off: the game's ", 0, 0, name);
    R.gm_told = (u8)(((u32)name >> 2) | 0x80);
    return 1;
}

/* pinheck.py's stub for each call of a start: t8 the start, t9 its name, v1 where a held one goes on (0: back to
   the caller, as if the start had run). A held one gives v0 = 1. */
__asm__(".section .text\n.set push\n.set noreorder\n.globl pad_gate\npad_gate:\n"
        "addiu $sp,$sp,-48\nsw $ra,44($sp)\nsw $a0,16($sp)\nsw $a1,20($sp)\nsw $a2,24($sp)\nsw $a3,28($sp)\n"
        "sw $t8,32($sp)\nsw $v1,36($sp)\njal pad_gate_ask\nmove $a0,$t9\n"
        "lw $ra,44($sp)\nlw $a0,16($sp)\nlw $a1,20($sp)\nlw $a2,24($sp)\nlw $a3,28($sp)\n"
        "lw $t8,32($sp)\nlw $v1,36($sp)\nbnez $v0,1f\naddiu $sp,$sp,48\njr $t8\nnop\n"
        "1: bnez $v1,2f\nnop\njr $ra\nnop\n2: jr $v1\nmove $v1,$zero\n"
        /* a read of the running mode's number just before a start: 0 reads as another mode's while we hold */
        ".globl pad_mode_read\npad_mode_read:\nlui $v1,%hi(GAME_hold_status)\nlbu $v1,%lo(GAME_hold_status)($v1)\n"
        "bnez $v1,3f\nlui $v1,%hi(PAD_RUN+8)\nlbu $v1,%lo(PAD_RUN+8)($v1)\njr $ra\nnop\n"
        "3: lui $v1,%hi(GAME_hold_status)\nlbu $v1,%lo(GAME_hold_status)($v1)\njr $ra\nnop\n.set pop\n");
extern void pad_gate(void), pad_mode_read(void);

/* what a mode's run took from the game: its ball save, its balls, its held coil */
static void give_back(int i, u32 now)
{
    if (R.m[i].save_until > now && GAME_save_timer <= R.m[i].save_until - now + 20) {
        /* our ball save ends with the mode: the game's own save gets what it had left */
        u32 left = R.m[i].game_save_until > now ? R.m[i].game_save_until - now : 0;
        GAME_save_timer = left;
        R.prev_save = left;
    }
    R.m[i].save_until = 0;
    R.m[i].mb = 0;
    if (R.hold_coil != NO_COIL && R.hold_owner == i)
        hold_off(" (the mode ended)");
}

static void stop(int i, const char *why)
{
    u32 now = GAME_millis;
    if (!R.m[i].running)
        return;
    R.m[i].running = 0;
    R.m[i].ended_at = now | 1;                      /* cooldown (PAD-1508): never 0 */
    {
        int k;                                      /* a mode inside this one ends with it */
        for (k = 0; k < D.count; k++)
            if (D.mode[k].inside == i + 1 && R.m[k].running)
                stop(k, "the mode it runs inside ended)");
    }
    give_back(i, now);
    R.m[i].carry = 0;
    if (why) {
        log3(i, "ended (", 0, 0, why);
        log3(i, "total ", 1, R.m[i].total, 0);
        sound(i, 3);
    }
    blk_ended(i, why);                               /* its end blocks */
    if (R.shown == i) {
        int k;
        R.shown = 0xFF;
        for (k = 0; k < D.count; k++)
            if (R.m[k].running)
                R.shown = k;
    }
}

static void stop_all(const char *why)
{
    int i;
    for (i = 0; i < D.count; i++)
        stop(i, why);
    draw(GAME_millis);
}

static u32 score_now(void)
{
    return GAME_score_array[GAME_player & 3 ? GAME_player : 1];
}

static u32 award(u32 points)
{
    u32 before = score_now();
    if (ability() == AB_POINTS)                     /* PAD-2496 */
        points *= 2;
    GAME_add_score(points, 0);
    CARDS.points[player_up()] += score_now() - before;       /* PAD-2496 */
    return score_now() - before;
}

/* ------------------------------------------------------------------ co-op and teams (PAD-2137) */
#define CO_BANNER_MS 4000u                          /* the team score at each ball's start */
#define CO_RESULT_MS 10000u                         /* the game's result, in attract */
#ifdef TEXT_ABI_AMH
#define put_score put_num                           /* 13 characters: no commas */
#define CO_T1 "T1 "
#define CO_T2 "T2 "
#else
#define put_score put_grouped
#define CO_T1 "TEAM 1 "
#define CO_T2 "TEAM 2 "
#endif

static int co_players(void)
{
    int n = GAME_players;
    if (n > 4)
        n = 4;
    if (n < GAME_player)
        n = GAME_player;
    if (n > R.co_n)
        R.co_n = (u8)n;
    return R.co_n;
}

/* the side player p (1-4) plays for: co-op 1 (all one team), teams 1 (players 1, 3) or 2 (2, 4), else p */
static int co_side_of(int p)
{
    return R.co == 1 ? 1 : R.co == 2 ? ((p - 1) & 1) + 1 : p;
}

static int co_up(void)
{
    return co_side_of(GAME_player >= 1 && GAME_player <= 4 ? GAME_player : 1);
}

/* "[pad] <b>\r\n" (a longer line than log3 takes) */
static void co_log(const char *b)
{
    say("[pad] ");
    say(b);
    say("\r\n");
}

static char *co_teams(char *p, u32 a, u32 b)
{
    p = put_num(put_str(p, "team 1 ", 8), a);
    return put_num(put_str(p, ", team 2 ", 10), b);
}

/* the side's total: its players' scores added up */
static u32 co_total(int side)
{
    int q, n = co_players();
    u32 t = 0;
    for (q = 1; q <= n && q <= 4; q++)
        if (co_side_of(q) == side)
            t += GAME_score_array[q];
    return t;
}

/* teams: the side up plays on its own progress, so a new side's turn swaps the other side's in */
static void co_turn(void)
{
    int i, s;
    if (R.co != 2)
        return;
    s = co_up();
    if (s == R.co_side)
        return;
    for (i = 0; i < D.count; i++) {
        u32 e = R.m[i].ended_at;
        u16 h = R.m[i].hits;
        u8 o = R.m[i].once, r = R.m[i].runs, c = R.m[i].combo_i, g0 = R.m[i].got[0], g1 = R.m[i].got[1],
           g2 = R.m[i].got[2];
        R.m[i].ended_at = R.co_other[i].ended_at;
        R.m[i].hits = R.co_other[i].hits;
        R.m[i].once = R.co_other[i].once;
        R.m[i].runs = R.co_other[i].runs;
        R.m[i].combo_i = R.co_other[i].combo_i;
        R.m[i].got[0] = R.co_other[i].got[0];
        R.m[i].got[1] = R.co_other[i].got[1];
        R.m[i].got[2] = R.co_other[i].got[2];
        R.co_other[i].ended_at = e;
        R.co_other[i].hits = h;
        R.co_other[i].once = o;
        R.co_other[i].runs = r;
        R.co_other[i].combo_i = c;
        R.co_other[i].got[0] = g0;
        R.co_other[i].got[1] = g1;
        R.co_other[i].got[2] = g2;
    }
    {
        char b[80], *p = put_num(put_str(b, "teams: team ", 16), (u32)s);
        p = put_num(put_str(p, " up - its own modes' progress (was team ", 48), R.co_side);
        put_str(p, "'s)", 4);
        co_log(b);
    }
    R.co_side = (u8)s;
}

#include "padcards.c"

static void co_new_game(void)
{
    int i;
    R.co = D.pad1 <= 2 ? D.pad1 : 0;
    R.co_n = 0;
    R.co_side = 1;
    R.co_show = 0;
    R.co_until = 0;
    R.co_a = R.co_b = 0;
    cd_new_game();                                  /* PAD-2496 */
    for (i = 0; i < MAX_MODES; i++) {
        R.co_other[i].ended_at = 0;
        R.co_other[i].hits = 0;
        R.co_other[i].once = R.co_other[i].runs = R.co_other[i].combo_i = 0;
        R.co_other[i].got[0] = R.co_other[i].got[1] = R.co_other[i].got[2] = 0;
    }
    if (R.co)
        co_log(R.co == 1 ? "co-op: game start - Co-op (every player on one team)" :
                           "co-op: game start - Teams (players 1 and 3 against 2 and 4)");
}

static void draw(u32 now);

/* a ball's start with 2 or more players: the team score for 4 s */
static void co_ball(u32 now)
{
    char b[120], *p;
    if (!R.co || co_players() < 2)
        return;
    p = put_str(b, R.co == 1 ? "co-op: ball start, player " : "teams: ball start, player ", 32);
    p = put_num(p, GAME_player);
    if (R.co == 1)
        put_num(put_str(p, " - team score ", 16), co_total(1));
    else
        co_teams(put_str(put_num(put_str(p, " (team ", 8), (u32)co_up()), ") - ", 4), co_total(1), co_total(2));
    co_log(b);
    R.co_seen = 1;
    R.co_show = 1;
    R.co_until = now + CO_BANNER_MS;
    draw(now);
}

/* the game's end: co-op's total against the best for that many players, or which team won */
static void co_game_end(u32 now)
{
    int n = co_players();
    char b[120], *p;
    cd_ball_end();                                  /* PAD-2496 */
    if (!R.co)
        return;
    if (n < 2) {
        co_log(R.co == 1 ? "co-op: game over - one player, no team score" : "teams: game over - one player, no teams");
        return;
    }
    if (R.co == 1) {
        u32 t = R.co_a, *best = &R.co_best[n - 2];   /* the last totals seen in play: the game
                                                         clears its scores at its game over */
        R.co_res = 1;
        R.co_b = *best;
        R.co_new = t > *best;
        p = put_num(put_str(b, "co-op: game over - ", 24), (u32)n);
        p = put_num(put_str(p, " players, team score ", 24), t);
        if (R.co_new) {
            p = put_num(put_str(p, ", NEW CO-OP RECORD (was ", 26), *best);
            put_str(p, "; kept until the power goes off)", 40);
            *best = t;
        } else
            put_num(put_str(p, ", record ", 10), *best);
    } else {
        R.co_res = R.co_a > R.co_b ? 2 : R.co_b > R.co_a ? 3 : 4;
        R.co_new = 0;
        p = put_str(b, R.co_res == 2 ? "teams: game over - TEAM 1 WINS, " : R.co_res == 3 ?
                       "teams: game over - TEAM 2 WINS, " : "teams: game over - A TIE, ", 40);
        co_teams(p, R.co_a, R.co_b);
    }
    co_log(b);
    R.co_n = (u8)n;
    R.co_show = 2;
    R.co_until = now + CO_RESULT_MS;
    draw(now);
}

/* the team score or the result on the text lines: 1 when drawn (no mode's panel is up) */
static int co_text(u32 now)
{
    char l[3][TEXT_MAX + 8], *p;
    int n = 2, k;
    u32 key = 0x2137;
    if (R.co_show > 1 && !R.active && now >= R.co_until && aw_next(now))
        ;                                           /* PAD-2496: the result or an award made way for the next one */
    if (!R.co_show || now >= R.co_until || (R.co_show == 1 && !R.live) || (R.co_show > 1 && R.active)) {
        if (R.co_show)
            co_log(R.co_show == 3 ? "co-op: awards off the display" : R.co_show == 1 ? "co-op: team score off the display" : "co-op: result off the display");
        R.co_show = 0;
        return 0;
    }
    if (R.co_show == 3) {
        n = aw_lines(l, now);
    } else if (R.co_show == 1 && R.co == 1) {
        put_str(l[0], "TEAM SCORE", 12);
        put_score(l[1], co_total(1));
    } else if (R.co_show == 1) {
        put_score(put_str(l[0], CO_T1, 8), co_total(1));
        put_score(put_str(l[1], CO_T2, 8), co_total(2));
    } else if (R.co_res == 1) {
#ifdef TEXT_ABI_AMH
        /* two lines of 13: "2P CO-OP" and the total, "NEW RECORD" in turn when it is one */
        p = put_str(put_num(l[0], R.co_n), "P CO-OP", 8);
        if (R.co_new && (R.co_until - now) / 2000 % 2 == 0)
            put_str(l[0], "NEW RECORD", 12);
        (void)p;
#else
        put_str(put_num(put_str(l[0], "CO-OP ", 8), R.co_n), " PLAYERS", 8);
        if (R.co_new)
            put_str(l[2], "NEW CO-OP RECORD", 18);
        else
            put_score(put_str(l[2], "RECORD ", 8), R.co_b);
        n = 3;
#endif
        put_score(l[1], R.co_a);
    } else {
        put_str(l[0], R.co_res == 2 ? "TEAM 1 WINS" : R.co_res == 3 ? "TEAM 2 WINS" : "A TIE", 12);
#ifdef TEXT_ABI_AMH
        if ((R.co_until - now) / 2000 % 2 == 0)
            put_score(put_str(l[1], CO_T1, 8), R.co_a);
        else
            put_score(put_str(l[1], CO_T2, 8), R.co_b);
#else
        put_score(put_str(l[1], CO_T1, 8), R.co_a);
        put_score(put_str(l[2], CO_T2, 8), R.co_b);
        n = 3;
#endif
    }
    for (k = 0; k < n; k++)
        for (p = l[k]; *p; p++)
            key = key * 31 + (u8)*p;
    if (R.drawn_lines && (R.drawn_lines != 1 || R.drawn_to > 1))    /* PAD-2367: a mode's panel stood elsewhere */
        undraw();
#ifdef TEXT_ABI_AMH
    /* PAD-2496: after a game its own high scores come round on the same lines, and on the one under them */
    if (R.drawn_lines == 1 && key == R.drawn_key && now - R.drawn_ms < (R.co_show > 1 ? 200 : 1000))
        return 1;
    if (R.co_show > 1)
        text_line_clear(2);
#else
    if (R.drawn_lines == 1 && key == R.drawn_key && now - R.drawn_ms < 1000)
        return 1;
#endif
    R.drawn_key = key;
#ifndef TEXT_ABI_AMH
    GAME_text_show(GAME_this, 3, 1);
#endif
    R.drawn_lines = 1;
    for (k = 0; k < n; k++) {
#ifndef TEXT_ABI_AMH
        text_line_clear(k);
#endif
        centred(k, l[k], len_of(l[k], TEXT_MAX));
    }
    R.co_l2 = n > 2;
    R.drawn_ms = now;
    return 1;
}

static void start(int i, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    R.m[i].running = 1;
    R.pend[i] = R.m[i].told = 0;                      /* PAD-2367 */
    quiet_set(i, m->rules & RULE_QUIET);
    R.m[i].hits = 0;
    R.m[i].made = 0;
    R.m[i].total = 0;
    R.m[i].added = 0;
    R.m[i].mb = 0;
    R.m[i].combo_i = 0;
    R.m[i].once = 3;
    R.m[i].runs++;
    CARDS.started[player_up()]++;                    /* PAD-2496 */
    R.m[i].at_done = 0;
    R.m[i].got[0] = R.m[i].got[1] = R.m[i].got[2] = 0;
    log_levels(i);                                  /* PAD-2130: the player up's levels */
    R.m[i].ends_at = m_seconds(i) ? now + 1000u * m_seconds(i) : 0;
    log3(i, "STARTED, seconds ", 1, m_seconds(i), 0);
    if (R.co)                                       /* PAD-2137: one team's progress, all its players' */
        log2n(i, R.co == 1 ? "co-op: for team " : "teams: for team ", (u32)co_up(), ", start this game ", R.m[i].runs);
    sound(i, 0);
    pulse(i, 0, now);
    if (m->hold_mode == HOLD_ON_START)
        hold_on(i, now);
    if (m_ball_save(i)) {
        R.m[i].save_until = now + 1000u * m_ball_save(i);
        R.m[i].game_save_until = now + GAME_save_timer;
        save_at_least(1000u * m_ball_save(i));
        log3(i, "ball save s ", 1, m_ball_save(i), 0);
    }
    if (m->mb_balls) {
        if (any_bits(m->multiball_on))
            R.m[i].mb = 1;                          /* waits for a multiball_on hit */
        else
            serve(i, now);
    }
    blk_started(i);                                 /* its start blocks */
    R.shown = i;
    draw(now);
}

/* why mode i may not start (or count toward a start) now, or 0: start_once, and Spike 2's
   start_max, cooldown and start_needs (PAD-1508) */
static const char *blocked(int i, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    if ((m->flags & F_ONCE_GAME) && (R.m[i].once & 2))
        return "already ran this game (start_once)";
    if ((m->flags & F_ONCE_BALL) && (R.m[i].once & 1))
        return "already ran this ball (start_once)";
    if (m->start_max && R.m[i].runs >= m->start_max)
        return "started its start_max times this game";
    if (m->cooldown && R.m[i].ended_at && now - R.m[i].ended_at < 1000u * m->cooldown)
        return "cooling down";
    if (m->needs) {
        int k = m->needs - 1;
        if (k >= D.count || !(R.m[k].once & ((m->rules & RULE_NEEDS_BALL) ? 1 : 2)))
            return "its start_needs mode has not run";
    }
    if (m->inside && (m->inside - 1 >= D.count || !R.m[m->inside - 1].running))
        return "the mode it runs inside is not running";
    if (!(m->rules & RULE_GM_IGNORE) && game_mode_on())
        return "one of the game's own modes is running";
    return 0;
}

/* a start switch hit or a start rule fired: it counts toward start_count; a switch start also
   waits for its start_also lines */
/* PAD-2367: mode i's start is earned: now, or with start_at when a ball next hits one of its switches */
static void earned_now(int i, u32 now)
{
    if (!any_bits(D.mode[i].start_at)) {
        start(i, now);
        return;
    }
    if (R.pend[i])
        return;
    R.pend[i] = (u8)co_up();
    R.m[i].hits = R.m[i].got[0] = R.m[i].got[1] = R.m[i].got[2] = 0;
    log3(i, "start earned: waits for a ball on start_at", 0, 0, 0);
}

#include "padrules.c"

/* PAD-2493: with starts_on = select the start goes on the list of modes, which opens when every mode had its look */
static void earned(int i, u32 now)
{
    if (!D.mode[i].select) {
        earned_now(i, now);
        return;
    }
    if (R.sel_n || (R.sel_want & (1u << i)))
        return;
    R.sel_want |= 1u << i;
    log3(i, "start earned: it goes on the mode list", 0, 0, 0);
}

/* PAD-2367: a ball on sw: the starts waiting for it there, each only for the side that earned it */
static void ball_at(int sw, u32 now)
{
    int i;
    for (i = 0; i < D.count; i++) {
        if (!R.pend[i] || R.m[i].running || !(D.mode[i].start_at[sw >> 3] & (1 << (sw & 7))))
            continue;
        if (R.pend[i] != co_up()) {
            log2n(i, "start dropped: earned by ", R.pend[i], ", up is ", (u32)co_up());
            R.pend[i] = 0;
            continue;
        }
        if (blocked(i, now))
            continue;                               /* it goes on waiting */
        log3(i, "a ball on start_at: starts here, switch ", 1, (u32)sw, 0);
        start(i, now);
    }
}

static void count_up_as(int i, const char *why, u32 n, u32 now, int is_switch, int count)
{
    const struct pad_mode *m = &D.mode[i];
    const char *no;
    int need = (int)m_need(i), k, waiting = 0;
    if (R.m[i].running || R.pend[i])                /* PAD-2367: earned already, it waits for start_at */
        return;
    no = blocked(i, now);
    if (no) {
        log3(i, why, 1, n, 0);
        log3(i, "  not counted: ", 0, 0, no);
        return;
    }
    if (count && R.m[i].hits < need) {
        R.m[i].hits++;
        log3(i, why, 1, n, 0);
        log3(i, "  hits ", 1, R.m[i].hits, 0);
    }
    if (R.m[i].hits < need)
        return;
    for (k = 0; k < m->also_n; k++)
        if (R.m[i].got[k] < m->also[k].count)
            waiting++;
    if (is_switch && waiting) {
        log3(i, "start shots made - waiting for start_also lines: ", 1, (u32)waiting, 0);
        return;
    }
    earned(i, now);
}

static void count_up(int i, const char *why, u32 n, u32 now)
{
    count_up_as(i, why, n, now, 0, 1);
}

/* start_also (PAD-1508): a hit of one of its lines' switches counts, in any order */
static int also_hit(int i, int sw, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    int k, hit = 0, byte = sw >> 3, bit = 1 << (sw & 7);
    for (k = 0; k < m->also_n; k++) {
        const char *no;
        if (!(m->also[k].sw[byte] & bit) || R.m[i].got[k] >= m->also[k].count)
            continue;
        no = blocked(i, now);
        if (no) {
            log3(i, "start_also not counted: ", 0, 0, no);
            return 0;
        }
        R.m[i].got[k]++;
        hit = 1;
        log2n(i, "start_also ", (u32)(k + 1), ", hits ", R.m[i].got[k]);
    }
    return hit;
}

/* what a hit of sw pays while mode i runs: the first shot_points line holding it, else points
   when it is one of the shots; *scores 0 when it does not score (PAD-1508) */
static u32 value_of(int i, int sw, int *scores)
{
    const struct pad_mode *m = &D.mode[i];
    int k, byte = sw >> 3, bit = 1 << (sw & 7);
    for (k = 0; k < m->sp_n; k++)
        if (m->sp[k].sw[byte] & bit) {
            *scores = 1;
            return m->sp[k].points;
        }
    *scores = (m->shots[byte] & bit) != 0;
    return m->points;
}

static void raise_ev(int ev, u32 now)
{
    static const char *const name[7] = {"ball_start", "first_ball", "last_ball", "valid_playfield",
                                        "ball_saved", "extra_ball", "multiball_end"};
    u32 ended = 0;
    int i, k;
    for (k = 0; k < 6; k++)
        if (ev & (1 << k))
            break;
    log3(-1, "event ", 0, 0, name[k]);
    if (ev & EV_BALL_SAVED)
        blk_saved();                                /* PAD-2743 */
    for (i = 0; i < D.count; i++)                   /* PAD-2493: ends_on = event; one that ends does not start on it */
        if (R.m[i].running && D.mode[i].ends_on == ENDS_EVENT && (D.mode[i].ends_ev & ev)) {
            ended |= 1u << i;
            stop(i, "its end event)");
            draw(now);
        }
    for (i = 0; i < D.count; i++)
        if (!R.m[i].running && (D.mode[i].start_on & ev) && !(ended & (1u << i)))
            count_up(i, "start_on event ", (u32)k, now);
    sel_consider(now);
}

static void shot(int i, int sw, u32 now, u32 value)
{
    const struct pad_mode *m = &D.mode[i];
    u32 got = award((m->rules & RULE_RISING) ? value * (u32)(R.m[i].made + 1) : value);
    R.m[i].made++;
    R.m[i].total += got;
    log3(i, "shot on switch ", 1, sw, 0);
    log3(i, "  points scored ", 1, got, 0);
    log3(i, "  player score ", 1, score_now(), 0);
    if (!m->shot_every || R.m[i].made % m->shot_every == 0)
        sound(i, 1);
    pulse(i, 1, now);
    if (m->hold_mode == HOLD_ON_SHOTS)
        hold_on(i, now);
    R.shown = i;
    blk_any_shot(i, sw);                               /* its any-shot blocks (they may end it) */
    if (!R.m[i].running) {
        draw(now);
        return;
    }
    if (m_complete(i) && R.m[i].made >= m_complete(i)) {
        u32 bonus;
        CARDS.won[player_up()]++;                    /* PAD-2496 */
        bonus = m->complete_points ? award(m->complete_points) : 0;
        R.m[i].total += bonus;
        log3(i, "COMPLETED, bonus ", 1, bonus, 0);
        log3(i, "total ", 1, R.m[i].total, 0);
        sound(i, 2);
        pulse(i, 2, now);
        stop(i, 0);
    }
    draw(now);
}

static void combo(int i, int sw, u32 now)
{
    const struct pad_mode *m = &D.mode[i];
    int k = R.m[i].combo_i;
    if (k && m->combo_seconds && now - R.m[i].combo_ms > 1000u * m->combo_seconds)
        k = 0;                                      /* too slow: from the first again (0: no limit) */
    if (sw == m->combo[k]) {
        k++;
    } else if (sw == m->combo[0]) {
        k = 1;
    } else {
        R.m[i].combo_i = (u8)k;
        return;                                     /* another switch between: no matter */
    }
    R.m[i].combo_ms = now;
    if (k >= m->combo_n) {
        R.m[i].combo_i = 0;
        count_up(i, "start_combo made, last switch ", (u32)sw, now);
        return;
    }
    R.m[i].combo_i = (u8)k;
}

static void on_switch(int sw, u32 now)
{
    int i, byte = sw >> 3, bit = 1 << (sw & 7);
    u32 ran = 0;                                    /* the modes that ran before the switch */
    ball_at(sw, now);                               /* PAD-2367 */
    for (i = 0; i < D.count; i++)
        if (R.m[i].running)
            ran |= 1u << i;
    if (!R.valid_done && R.base != 0xFF && sw != D.lane && !(D.trough[byte] & bit)) {
        R.valid_done = 1;                           /* the ball's first playfield switch */
        raise_ev(EV_VALID_PLAYFIELD, now);
    }
    for (i = 0; i < D.count; i++) {
        const struct pad_mode *m = &D.mode[i];
        if (R.m[i].running) {
            int took = pc_shot(i, sw);              /* PAD-2495: its own code first; it may end the mode */
            if (!R.m[i].running) {
                draw(now);
                continue;
            }
            if (R.m[i].mb == 1 && (m->multiball_on[byte] & bit))
                serve(i, now);
            if (m->add_ball[byte] & bit)
                add_ball(i, sw, now);
            if (m->hold_mode == HOLD_ON_SWITCHES && (m->hold_on[byte] & bit))
                hold_on(i, now);
            {
                int scores;
                u32 v = value_of(i, sw, &scores);
                if (scores && !took)
                    shot(i, sw, now, v);
            }
            if (R.m[i].running && (m->end_shots[byte] & bit)) {
                log3(i, "end shot, switch ", 1, (u32)sw, 0);
                stop(i, "end shot)");
                draw(now);
            }
        } else {
            int also;
            if (m->combo_n)
                combo(i, sw, now);
            also = also_hit(i, sw, now);
            if (!R.m[i].running && (m->start[byte] & bit))
                count_up_as(i, "start switch ", (u32)sw, now, 1, 1);
            else if (also && !R.m[i].running && R.m[i].hits >= m_need(i))
                count_up_as(i, "start_also met, switch ", (u32)sw, now, 1, 0);
            if (!R.m[i].running)
                pc_idle(i, sw);
        }
    }
    blk_switch(sw, ran, now);                       /* the blocks' switch, shot and combo scripts */
    sel_consider(now);                              /* PAD-2493 */
}

/* a new ball: start counts (start_count_reset = ball) and start_once ball reset; its ball events
   wait for the ball in play */
static void new_ball(void)
{
    int i;
    carry_next();                                   /* PAD-2493: before the side's progress is swapped */
    co_turn();                                      /* PAD-2137: teams, the side up's own progress */
    for (i = 0; i < D.count; i++) {
        if (D.mode[i].flags & F_RESET_BALL)
            R.m[i].hits = R.m[i].got[0] = R.m[i].got[1] = R.m[i].got[2] = 0;
        R.m[i].once &= (u8)~1;
        R.m[i].combo_i = 0;
    }
    R.valid_done = 0;
    R.base = 0xFF;
    cd_ball_end();                                  /* PAD-2496 */
    CARDS.over = CARDS.saved = 0;
    blk_ball_start();
    R.ev_pending = EV_BALL_START | (GAME_ball == 1 ? EV_FIRST_BALL : 0) |
                   (GAME_ball + 1 == GAME_ball_limit && !GAME_extra_balls ? EV_LAST_BALL : 0);
}

/* what the game says now: a new game, a ball, the ball's end, tilt, the game's end */
static void track(void)
{
    int active = GAME_ball != 0, i;
    int tilted = GAME_tilt != 0;
    if (active && !R.active) {
        for (i = 0; i < D.count; i++) {
            stop(i, 0);
            R.pend[i] = 0;
            R.m[i].hits = 0;
            R.m[i].once = 0;
            R.m[i].score_done = 0;
            R.m[i].runs = 0;
            R.m[i].ended_at = 0;
            R.m[i].got[0] = R.m[i].got[1] = R.m[i].got[2] = 0;
        }
        R.player = R.ball = 0xFF;
        R.prev_extra = GAME_extra_balls;
        log3(-1, "new game: start counts reset", 0, 0, 0);
        co_new_game();                              /* PAD-2137: this game's co-op style */
        blk_game_start();
    }
    if (active && R.co) {                   /* PAD-2137: the sides' totals, kept for the game over */
        u32 a = co_total(1), b = co_total(2);
        if (a > R.co_a)
            R.co_a = a;
        if (b > R.co_b)
            R.co_b = b;
    }
    if (!active && R.active) {
        if (R.live)
            blk_ball_end();
        R.live = 0;
        stop_all("the game ended)");
        log3(-1, "game over", 0, 0, 0);
        R.active = 0;                       /* so the result is drawn now, not taken off at once */
        co_game_end(GAME_millis);                   /* PAD-2137: the team score's result */
    }
    if (active && (GAME_player != R.player || GAME_ball != R.ball)) {
        if (R.live) {
            blk_ball_end();
            ball_over("the ball ended)");
        }
        R.player = GAME_player;
        R.ball = GAME_ball;
        R.live = GAME_ball_active && !tilted;
        R.co_seen = 0;
        R.gm_seen = 0;
        log3(-1, "ball ", 1, GAME_ball, R.live ? " started" : " (not live)");
        if (R.live) {
            new_ball();
            co_ball(GAME_millis);                   /* PAD-2137: the team score for 4 s */
        }
    } else if (active && !R.live && GAME_ball_active && !tilted && R.tilted == 0) {
        R.live = 1;                         /* a ball made live again (ball_active back) */
        new_ball();
        if (!R.co_seen)
            co_ball(GAME_millis);           /* PAD-2137: a plunger game's ball goes live at the plunge */
    }
    if (R.live && tilted && !R.tilted) {
        blk_ball_end();
        R.live = 0;
        ball_over("tilt)");
    }
    if (R.live && !GAME_ball_active) {
        blk_ball_end();
        R.live = 0;
        ball_over("the ball ended)");
    }
    R.active = active;
    R.tilted = tilted;
}

/* the game events that are not a switch: the ball in play, a ball save, an extra ball, a
   multiball's end, a score */
static void events(u32 now)
{
    int i, was_multi = R.multi;
    u32 save = GAME_save_timer;
    u8 extra = GAME_extra_balls;
    count_balls(now);
    if (R.live && R.ev_pending && GAME_phase == 3) {
        int ev = R.ev_pending, k;
        R.ev_pending = 0;
        for (k = 0; k < 3; k++)
            if (ev & (1 << k))
                raise_ev(1 << k, now);
    }
    if (R.live && !GAME_tilt && R.prev_save >= 50 && !save && now >= R.our_save_until &&
        (GAME_load_timer || GAME_ball_queue))
        raise_ev(EV_BALL_SAVED, now);               /* the game spent its save on a drain: it cut
                                                       the save and served the ball back at once */
    R.prev_save = save;
    if (R.active && extra > R.prev_extra)
        raise_ev(EV_EXTRA_BALL, now);
    R.prev_extra = extra;
    if (was_multi && R.live && R.inplay <= 1 && R.single_since && now - R.single_since >= 500) {
        R.multi = 0;                                /* one ball, settled: the multiball is over */
        raise_ev(EV_MULTIBALL_END, now);
    }
    if (!R.live)
        return;
    for (i = 0; i < D.count; i++) {
        const struct pad_mode *m = &D.mode[i];
        int p = GAME_player & 3 ? GAME_player : 1;
        u32 sc = score_now();
        if (R.co && m->start_score) {               /* PAD-2137: once a team, at its players' total */
            p = co_up();
            sc = co_total(p);
        }
        if (m->start_score && !R.m[i].running && !(R.m[i].score_done & (1 << p)) && sc >= m->start_score &&
            ((m->rules & RULE_GM_IGNORE) || !game_mode_on())) {      /* PAD-2487: due, it waits for the game's mode */
            R.m[i].score_done |= (u8)(1 << p);
            count_up(i, R.co ? "start_score reached by the team's total " : "start_score reached ", sc, now);
        }
    }
}

/* one group of lamps in one pattern. PAD-1508: solid / blink / pulse (the level rising and falling) / chase (one
   lamp at a time, lowest number first), rate times a second; not: lamps left alone (another group's) */
static void lamp_group(const u8 *map, const u8 *not, u8 full, u8 pat, u32 rate, u32 now)
{
    int n, lit = 0, on = -1, count = 0;
    u8 level = full;
    if (pat == PAT_BLINK && ((now / (500u / rate)) & 1))
        level = 0;
    if (pat == PAT_PULSE) {
        u32 per = 1000u / rate, ph = now % per;
        level = (u8)((ph < per / 2 ? ph : per - ph) * 2u * full / per);
    }
    if (pat == PAT_CHASE) {
        for (n = 0; n < 64; n++)
            if (bit_of(map, n))
                count++;
        on = (int)((now / (1000u / rate)) % (u32)(count ? count : 1));
    }
    for (n = 0; n < 64; n++)
        if (bit_of(map, n)) {
            if (!not || !bit_of(not, n))
                GAME_lamp_ram[n] = (on < 0 || lit == on) ? level : 0;
            lit++;
        }
}

/* the mode's lamps over the game's: after houseKeeping filled the table for this ms */
static void lamps(u32 now)
{
    int i;
    for (i = 0; i < D.count; i++) {
        const struct pad_mode *m = &D.mode[i];
        u8 pat = m->pattern;
        if (!R.m[i].running || R.m[i].carry)
            continue;
        if (pat == PAT_AUTO)
            pat = m->lamp_blink ? PAT_BLINK : PAT_SOLID;
        if (any_bits(m->lamps))
            lamp_group(m->lamps, m->shot_lamps, m->lamp_level, pat, m->lamp_blink ? m->lamp_blink : 4, now);
        if (any_bits(m->shot_lamps))                /* PAD-2493: the shots that score */
            lamp_group(m->shot_lamps, 0, m->shot_level, m->shot_pat, 4, now);
    }
    blk_lamps();                                    /* the lamps a blocks mode holds, over those */
}

#include "padsounds.c"

static void init(u32 now)
{
    u8 *p = (u8 *)&R;
    u32 k;
    for (k = 0; k < sizeof R; k++)
        p[k] = 0;
    CAP.pages = CAP.line = 0;
    CAP.next = 0;
    for (k = 0; k < sizeof CARDS; k++)
        ((u8 *)&CARDS)[k] = 0;
    R.magic = RUN_MAGIC;
    R.shown = 0xFF;
    R.player = R.ball = 0xFF;
    R.base = 0xFF;
    R.hold_coil = NO_COIL;
    R.minute_at = now;
    for (k = 0; k < 8; k++)
        R.prev[k] = GAME_switch_ram[k];
    R.last_ms = now;
    log3(-1, "PAD modes runtime: modes ", 1, D.magic == DATA_MAGIC ? D.count : 0,
         D.magic == DATA_MAGIC && D.off ? " (turned off)" : 0);
    blk_load();                                     /* the modes made of blocks: read once */
}

static void tick(void)
{
    u32 now = GAME_millis;
    int i, k;
    if (R.magic != RUN_MAGIC || now < R.last_ms)
        init(now);                          /* power-up, or the game started again */
    snd_tick();                             /* PAD-2134: the sounds, with modes or without */
    cap_tick(now);                          /* PAD-2489: and the callouts' words */
    if (D.magic != DATA_MAGIC || D.off || !D.count)
        return;
    if (now == R.last_ms && R.drawn_ms) {
        lamps(now);                         /* houseKeeping ran again this ms: ours over it again */
        return;
    }
    R.last_ms = now;
    track();
    cr_consider(now);                               /* PAD-2496 */
    events(now);
    for (k = 0; k < 8; k++) {
        u8 cur = GAME_switch_ram[k], rose = cur & ~R.prev[k];
        R.prev[k] = cur;
        if (rose && R.live && !GAME_tilt)
            for (i = 0; i < 8; i++)
                if (rose & (1 << i))
                    on_switch(k * 8 + i, now);
    }
    for (i = 0; i < D.count; i++) {
        if (!R.m[i].running)
            continue;
        if (R.m[i].ends_at && now < R.m[i].ends_at) {     /* sound_at (PAD-1508): at N s left */
            const struct pad_mode *m = &D.mode[i];
            for (k = 0; k < m->at_n; k++)
                if (!(R.m[i].at_done & (1 << k)) && m->at[k].secs < m_seconds(i) &&
                    R.m[i].ends_at - now <= 1000u * m->at[k].secs) {
                    R.m[i].at_done |= (u8)(1 << k);
                    log3(i, "seconds left ", 1, m->at[k].secs, 0);
                    sound_named(i, "sound_at ", m->at[k].sound);
                }
        }
        if (R.m[i].ends_at && now >= R.m[i].ends_at)
            stop(i, "time ran out)");
        else if (!R.m[i].carry && (D.mode[i].rules & RULE_GM_END) && game_mode_on())
            stop(i, "one of the game's own modes started)");
        else
            serve_tick(i, now);
    }
    sel_consider(now);                              /* PAD-2493: earned by a score, not by a switch */
    sel_tick(now);
    cd_tick(now);                                   /* PAD-2496 */
    launch_tick(now);
    blk_tick(now);
    hold_tick(now);
    gm_set();
    lamps(now);
    if (R.shown != 0xFF && R.m[R.shown].running && now - R.drawn_ms >= 100)
        draw(now);                          /* the time left: sent when it changes */
    else if (R.drawn_lines && (R.shown == 0xFF || !R.m[R.shown].running))
        draw(now);
}

#include "padblocks.c"
#include "padcaptions.c"

/* PAD-2487: where pad_mode_read finds R.gm_hold */
typedef char gm_hold_at[__builtin_offsetof(struct run, gm_hold) == PAD_GM_HOLD ? 1 : -1];

/* every variable fits the RAM hooks.py gives the runtime (ram: 0x800 bytes) */
typedef char pad_run_fits[sizeof(struct run) <= 0x800 ? 1 : -1];

/* the game's call: its houseKeeping, then the modes */
void pad_entry(void *self) __attribute__((section(".text.entry")));
void pad_entry(void *self)
{
    GAME_tick_target(self);
    tick();
}

/* the header the build reads: magic, version, the entry, the data's address, our RAM, and (version 2,
   PAD-2134) what the game's link_send calls are pointed at */
struct head {
    u32 magic, version;
    void (*entry)(void *);
    const struct pad_data *data;
    struct run *run;
    void (*link_send)(void *, int);
    void (*gate)(void), (*mode_read)(void);         /* version 3, PAD-2487 */
};
const struct head PAD_HEAD __attribute__((section(".head"), used)) = {
    0x48444150u /* "PADH" */, 3, pad_entry, &PAD_DATA, &PAD_RUN, pad_link_send, pad_gate, pad_mode_read,
};
