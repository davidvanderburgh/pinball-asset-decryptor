/* sam_feed.c - the score feed on Stern SAM (PAD-2756): each game's final scores, one JSON line out of the CPU board's
 * SERIAL A port (J4), for a small board or computer beside the machine (resources/score_relay) to post to the owner's
 * server. The line is what Stern Spike 1 sends (padvm/s1/s1_scorefeed.h), field for field in its order.
 *
 * One blob for every SAM game, and one built with -DPORT for a game whose own printf is not on SERIAL A (The Walking
 * Dead), which drives the port itself. The blob sits in the unused 0xFF filler of the game's own program, runs from flash wherever it
 * is put (built position independent, no .data and no .bss), and is told where the game keeps things by the block of words
 * at its start, which plugins/stern/sam_feed_patch.py fills in. That file finds the places by their code, says what each
 * is, and puts a jump in five of the game's functions; each hook runs the two instructions the jump replaced.
 *
 *   h_audit   the final scores are in: the game's own end-of-game audit starts, once a game
 *   h_hsbuf   the game's high score page was opened for a player: where their letters will be
 *   h_hsdone  ... and it closed
 *   h_match   the high scores are over, the match is next: with FEED_INITIALS the players not asked yet are asked on
 *             the same page (it counts down on the screen and closes by itself), and the reports go out
 *   h_tick    the scheduler's step, on its own stack: with FEED_LIVE a game's start, scores and end
 *
 * The game's threads give way only when they sleep, so nothing here is ever run twice at once. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned u32;
typedef unsigned long long u64;

#define FEED_LIVE 1
#define FEED_INITIALS 2

struct head {
    u32 magic, size;
    u32 o_audit, o_hsbuf, o_hsdone, o_match, o_tick;        /* the hooks, from the blob's start (made here) */
    volatile u8 *players, *up;                              /* bytes: how many play, whose turn it is */
    const volatile u8 *score;
    u32 kind;                                               /* 0: u32 each; 1: u32 and a byte of 4000000000s; 2: u64 */
    u32 print;                                              /* the game's own, to SERIAL A; 0 with PORT */
    volatile u16 *flags;
    volatile u32 *tick;
    u32 open, is_open, sleep;                               /* (page, 0, 0) -> its fields; (page); (ticks) */
    u32 page;
    u32 at_player, at_award, at_buf, at_len, at_abc, at_abc_shown;    /* the page's fields */
    u32 abc, abc_shown;
    u32 options;
    u32 ticks;                                              /* between two score events */
    char game[48], port[16];                                /* safe in a JSON string */
};
#define HIDDEN __attribute__((visibility("hidden")))
extern HIDDEN const struct head head;

/* calls one of the game's own functions. (ARM code like the game's: PinMAME does not run Thumb) */
extern HIDDEN u32 game(u32 a, u32 b, u32 c, u32 fn);
#define sleep(n) game(n, 0, 0, head.sleep)

#define NOT_PLAYING 0x210                                   /* flags: no game, or a tilt; the game asks before it adds points */
#define TYPING 0x40                                         /* flags: letters are being typed, so Start starts no game */

/* at the top of the CPU board's RAM, which no SAM game uses. Nothing clears it at power on: hence the mark. */
struct state {
    u32 mark, games;
    u32 n, waiting;                                         /* the game that ended */
    u64 score[4];
    char name[4][12];
    u8 asked[4];
    u8 *hs_buf;
    u32 hs_player;
    u32 on, over, quiet, number, next, last_n;              /* live */
    u64 sent[4];
    char *w;
    char line[640];                                         /* the longest is 420, and 200 after it are looked at */
};
#define S ((struct state *)0x0107f800)
#define MARK 0x53414d46u

__attribute__((used)) static void ready(void)
{
    u32 *p = (u32 *)S, i;
    if (S->mark == MARK) return;
    for (i = 0; i < sizeof(struct state) / 4; i++) ((volatile u32 *)p)[i] = 0;
    S->mark = MARK;
}

/* ---- the line -------------------------------------------------------------------------------------------------- */
static void put(const char *s)
{
    while ((*S->w = *s++)) S->w++;
}

/* no division in this CPU, and none of the compiler's here: a bit at a time, a digit at a time from the last one */
static void number(u64 v)
{
    char c[21], *p = c + 20;
    *p = 0;
    do {
        u32 rem = 0, i;
        for (i = 0; i < 64; i++) {
            rem = rem << 1 | (u32)(v >> 63);
            v <<= 1;
            if (rem >= 10) { rem -= 10; v |= 1; }
        }
        *--p = '0' + rem;
    } while (v);
    put(p);
}

static __attribute__((noinline)) void field(const char *key, u64 v)
{
    put(key);
    number(v);
}

static void begin(const char *event, u32 count)
{
    S->w = S->line;
    put("\n{\"source\":\"PAD score feed\",");              /* the newline ends whatever noise the relay has */
    if (event) { put("\"event\":\""); put(event); put("\","); }
    put("\"game\":\""); put(head.game); put("\",\"port\":\""); put(head.port);
    field("\",\"game_number\":", count);
}

static void scores(const u64 *v, u32 n)
{
    u32 i;
    put(",\"scores\":[");
    for (i = 0; i < n; i++) field(i ? "," : "", v[i]);
    put("]");
}

#ifdef PORT
/* the processor's first serial port, as every other SAM game sets it up: 57600 8N1, the bytes sent by the port itself */
#define REG(a) (*(volatile u32 *)(a))
#define US0 0xfffd0000u
static void port(const char *s, u32 n)
{
    u32 spin;
    if (REG(US0 + 0x20) != 0x2b || !(REG(US0 + 4) == 0x8c0)) {
        REG(0xffff4004) = 1 << 2;                           /* its clock */
        REG(0xffff0004) = 1 << 14;                          /* its pin */
        REG(US0 + 0x0c) = 0xffffffff;                       /* no interrupts */
        REG(US0) = 0xac;
        REG(US0 + 0x34) = 0;
        REG(US0 + 0x3c) = 0;
        REG(US0 + 0x20) = 0x2b;
        REG(US0 + 4) = 0x8c0;
        REG(US0 + 0x28) = 0;
        REG(US0) = 0x40;
    }
    REG(US0 + 0x38) = (u32)s;
    REG(US0 + 0x3c) = n;
    for (spin = 0; spin < 1000000 && REG(US0 + 0x3c); spin++) ;      /* 0.1 s for the longest line */
}
#endif

static void send(void)
{
    put("}\n");
#ifdef PORT
    port(S->line, S->w - S->line);
#else
    char *p = S->line, *q, keep;
    do {                                                    /* it takes 255 characters at a time */
        q = p + 200;
        keep = *q;
        *q = 0;
        game((u32)"%s", (u32)p, 0, head.print);
        *q = keep;
        p = q;
    } while (p < S->w);
#endif
}

/* ---- the game's state ------------------------------------------------------------------------------------------- */
static u32 players(void)
{
    u32 n = *head.players;
    return n >= 1 && n <= 4 ? n : 0;
}

static u64 score(u32 i)
{
    if (!head.kind) return *(volatile u32 *)(head.score + i * 4);
    const volatile u8 *p = head.score + i * 8;
    u32 lo = *(volatile u32 *)p;
    if (head.kind == 1) {
        u64 v = lo;
        u32 k;
        for (k = p[4]; k; k--) v += 4000000000u;
        return v;
    }
    return lo | (u64)*(volatile u32 *)(p + 4) << 32;
}

static void report(u32 player)                              /* 1 to 4: that player's; 0: the game's */
{
    u32 i, any = 0;
    begin(player ? "player_score" : 0, S->games);
    field(",\"game_type\":null,\"challenge\":null,\"time\":null,\"players\":", S->n);
    if (player) {
        field(",\"player\":", player);
        field(",\"score\":", S->score[player - 1]);
        put(",\"initials\":\""); put(S->name[player - 1]); put("\"");
    }
    scores(S->score, S->n);
    put(",\"insider\":[");
    for (i = 0; i < S->n; i++) { put(i ? ",null" : "null"); any |= S->name[i][0]; }
    put("]");
    if (any && !player) {
        put(",\"names\":[");
        for (i = 0; i < S->n; i++) { put(i ? ",\"" : "\""); put(S->name[i]); put("\""); }
        put("]");
    }
    send();
}

/* the letters the page left at *from*, without the spaces at the end */
static void name(u32 i, const volatile u8 *from)
{
    u32 k, n = 0;
    char *to = S->name[i];
    for (k = 0; k < 10; k++) {
        u8 c = from[k];
        if (c < 0x20 || c > 0x7e) break;
        to[k] = c == '"' || c == '\\' ? ' ' : c;
        if (to[k] != ' ') n = k + 1;
    }
    to[n] = 0;
    S->asked[i] = 1;
}

static void ask(u32 i)
{
    volatile u32 buf[3];
    u8 *p;
    u32 k;
    buf[0] = buf[1] = buf[2] = 0;
    for (k = 0; !(p = (u8 *)game(head.page, 0, 0, head.open)); k++) {
        if (k > 600) return;                                /* another page will not give way */
        sleep(1);
    }
    p[head.at_player] = i + 1;
    *(u32 *)(p + head.at_award) = 0;                        /* no "GRAND CHAMPION": the line stays out */
    *(volatile u32 **)(p + head.at_buf) = buf;
    p[head.at_len] = 3;
    *(u16 *)(p + head.at_abc) = head.abc;
    *(u16 *)(p + head.at_abc_shown) = head.abc_shown;
    while (game(head.page, 0, 0, head.is_open) & 0xff) sleep(1);
    name(i, (volatile u8 *)buf);
}

/* ---- the hooks -------------------------------------------------------------------------------------------------- */
__attribute__((used)) static void on_audit(void)
{
    u32 i;
    S->waiting = 0;
    S->n = players();
    if (!S->n) return;
    S->games++;
    S->over = S->on;
    for (i = 0; i < 4; i++) { S->score[i] = i < S->n ? score(i) : 0; S->name[i][0] = 0; S->asked[i] = 0; }
    if (head.options & FEED_INITIALS) { S->waiting = 1; *head.flags |= TYPING; }    /* or a new game would end this one's */
    else report(0);
}

__attribute__((used)) static void on_hsbuf(u8 *p)
{
    S->hs_player = p[head.at_player];
    S->hs_buf = *(u8 **)(p + head.at_buf);
}

__attribute__((used)) static void on_hsdone(void)
{
    if (S->hs_buf && S->hs_player >= 1 && S->hs_player <= 4) name(S->hs_player - 1, S->hs_buf);
    S->hs_buf = 0;
}

__attribute__((used)) static void on_match(void)
{
    u32 i;
    if (!S->waiting) return;
    S->waiting = 0;
    *head.flags |= TYPING;                                  /* the game's own page has cleared it */
    for (i = 0; i < S->n; i++) if (!S->asked[i]) ask(i);
    for (i = 1; i <= S->n; i++) { report(i); sleep(4); }
    report(0);
    *head.flags &= ~TYPING;
}

__attribute__((used)) static void on_tick(void)
{
    u32 n, i, now, moved = 0;
    const char *event = "score";
    u64 v[4];
    n = players();
    now = *head.tick;
    if (*head.flags & NOT_PLAYING) S->quiet++;              /* between two balls too, for the bonus */
    else S->quiet = 0;
    if (!n || (!S->on && S->quiet)) return;
    for (i = 0; i < n; i++) {
        v[i] = score(i);
        if (v[i] != S->sent[i]) moved |= v[i] < S->sent[i] ? 2 : 1;
    }
    if (S->over || S->quiet > 8192) { event = "game_end"; S->on = S->over = 0; }  /* or none for two minutes: it was cut short */
    else if (!S->on || moved & 2) { event = "game_start"; S->on = 1; S->number = S->games + 1; }
    else if (!(moved || n != S->last_n) || (int)(now - S->next) < 0) return;
    S->last_n = n;
    S->next = now + head.ticks;
    for (i = 0; i < 4; i++) S->sent[i] = i < n && S->on ? v[i] : 0;
    begin(event, S->number);
    field(",\"players\":", n);
    field(",\"player\":", *head.up);
    scores(v, n);
    send();
}

/* the two instructions a jump replaced go in at each `nop; nop`, and where the game goes on in the word after */
__asm__(
"   .section .text.0, \"ax\"\n   .arm\n   .globl head\n   .hidden head\n"
"head:\n"
"   .word 0x44454546, _end, h_audit - head, h_hsbuf - head, h_hsdone - head, h_match - head, h_tick - head\n"
"   .space 176 - 28\n"
".macro back\n   nop\n   nop\n   ldr pc, [pc, #-4]\n   .word 0\n.endm\n"
".macro hook fn\n   push {r0-r3, ip, lr}\n   bl ready\n   bl \\fn\n   pop {r0-r3, ip, lr}\n   back\n.endm\n"
"h_audit:  hook on_audit\n"
"h_hsdone: hook on_hsdone\n"
"h_match:  hook on_match\n"
"h_tick:   hook on_tick\n"
"h_hsbuf:  nop\n   nop\n   push {r0-r3, ip, lr}\n   bl ready\n   nop\n   bl on_hsbuf\n   pop {r0-r3, ip, lr}\n"   /* 4th: mov r0, page */
"   ldr pc, [pc, #-4]\n   .word 0\n"
"   .globl game\n   .hidden game\n"
"game:     push {r4, lr}\n   mov lr, pc\n   bx r3\n   pop {r4, lr}\n   bx lr\n"
"   .text\n");
_Static_assert(sizeof(struct head) == 176, "the space left for it above");
