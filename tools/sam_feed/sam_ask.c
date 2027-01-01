/* sam_ask.c - what the score feed on Stern SAM asks after a game (PAD-2756, PAD-2822): "SEND SCORES?", and the letters
 * of the players who typed none for a high score. A program of its own beside sam_feed.c, put in only when that is
 * wanted: no single gap in Family Guy's file holds both.
 *
 *   letters   the match's hook in sam_feed.c calls it: the question, and on Yes the letters, on the game's own page (it
 *             counts down on the screen and closes by itself). The game's high score music plays all through it
 *   h_page    the game's initials page starts, as a thread of its own: the question is drawn in its place when that is
 *             what it was opened for. Not a jump: the game's table of pages names this one instead */
#include "sam_feed.h"

struct head {
    u32 magic, size;
    u32 o_page, o_letters;                                  /* from the blob's start (made here) */
    volatile u32 *tick;
    u32 open, is_open, sleep;                               /* (page, 0, 0) -> its fields; (page); (ticks) */
    u32 page;
    u32 at_player, at_award, at_buf, at_len, at_abc, at_abc_shown;    /* the page's fields */
    u32 abc, abc_shown;
    u32 flippers;                                           /* () -> bit 0: the left one is held, bit 1: the right one */
    u32 clear, flip;                                        /* (): the surface to draw on is black; (1): it is shown */
    const volatile u16 *surface;                            /* which one that is now: they are 4096 bytes each */
    volatile u8 *start;                                     /* goes up by 1 at Start, while TYPING */
    u32 play;                                               /* (sound) */
    const volatile u16 *left, *right, *select;              /* the page's own clicks; 0: none */
    u32 post;                                               /* (event, its details) */
    const u32 *const volatile *listeners;                   /* one chain an event: {function, ?, next} */
    u32 typing, typed;                                      /* the events around the page */
    u32 name;                                               /* (player from 0, their letters); sam_feed.c */
};
extern HIDDEN const struct head head;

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
    game(i, (u32)buf, 0, head.name);
}

/* ---- "SEND SCORES?" --------------------------------------------------------------------------------------------- */
#define WIDTH 128
#define BRIGHT 0x0f                                         /* the high half lets the layer behind through */
#define DIM 0x05
#define SECOND 60                                           /* ticks */
#define NO_ANSWER 20                                        /* seconds, then it is No; the last ten are counted down */
#define MIDDLE 64

static const char big_set[] = "SENDCOR?", small_set[] = "NOYESPRTA0123456789";
static const u8 big[][10] = {
    {0x3e, 0x63, 0x60, 0x60, 0x3e, 0x03, 0x03, 0x03, 0x63, 0x3e}, {0x7f, 0x60, 0x60, 0x60, 0x7c, 0x60, 0x60, 0x60, 0x60, 0x7f},
    {0x63, 0x73, 0x73, 0x7b, 0x7b, 0x6f, 0x6f, 0x67, 0x67, 0x63}, {0x7c, 0x66, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x66, 0x7c},
    {0x3e, 0x63, 0x60, 0x60, 0x60, 0x60, 0x60, 0x60, 0x63, 0x3e}, {0x3e, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x3e},
    {0x7e, 0x63, 0x63, 0x63, 0x7e, 0x6c, 0x66, 0x66, 0x63, 0x63}, {0x3e, 0x63, 0x03, 0x06, 0x0c, 0x18, 0x18, 0x00, 0x18, 0x18}};
static const u8 small[][7] = {
    {0x11, 0x19, 0x19, 0x15, 0x13, 0x13, 0x11}, {0x0e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e}, {0x11, 0x11, 0x0a, 0x04, 0x04, 0x04, 0x04},
    {0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x1f}, {0x0f, 0x10, 0x10, 0x0e, 0x01, 0x01, 0x1e}, {0x1e, 0x11, 0x11, 0x1e, 0x10, 0x10, 0x10},
    {0x1e, 0x11, 0x11, 0x1e, 0x14, 0x12, 0x11}, {0x1f, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04}, {0x0e, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11},
    {0x0e, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0e}, {0x04, 0x0c, 0x04, 0x04, 0x04, 0x04, 0x0e}, {0x0e, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1f},
    {0x1f, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0e}, {0x02, 0x06, 0x0a, 0x12, 0x1f, 0x02, 0x02}, {0x1f, 0x10, 0x1e, 0x01, 0x01, 0x11, 0x0e},
    {0x06, 0x08, 0x10, 0x1e, 0x11, 0x11, 0x0e}, {0x1f, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08}, {0x0e, 0x11, 0x11, 0x0e, 0x11, 0x11, 0x0e},
    {0x0e, 0x11, 0x11, 0x0f, 0x01, 0x02, 0x0c}};

/* *set* says which letters *rows* has, each *w* dots wide and *h* high; a space is not in it */
static __attribute__((noinline)) void text(u8 *to, const char *s, const char *set, const u8 *rows, u32 w, u32 h, u8 shade)
{
    for (; *s; s++, to += w + 1) {
        const u8 *row = rows;
        const char *c = set;
        u32 x, y;
        while (*c && *c != *s) { c++; row += h; }
        if (!*c) continue;
        for (y = 0; y < h; y++)
            for (x = 0; x < w; x++) if (row[y] >> (w - 1 - x) & 1) to[y * WIDTH + x] = shade;
    }
}

static void draw(u32 yes, u32 left)                         /* *left*: the seconds to show, 0 for none */
{
    u8 *to, *box;
    char c[3];
    u32 x, y;
    game(0, 0, 0, head.clear);
    to = (u8 *)0x01080000 + (*head.surface << 12);
    text(to + 13, "SEND", big_set, big[0], 7, 10, BRIGHT);
    text(to + 52, "SCORES?", big_set, big[0], 7, 10, BRIGHT);
    box = to + 12 * WIDTH + (yes ? 78 : 14);
    for (y = 0; y < 11; y++) for (x = 0; x < 36; x++) box[y * WIDTH + x] = BRIGHT;
    text(to + 14 * WIDTH + 27, "NO", small_set, small[0], 5, 7, yes ? DIM : 0);
    text(to + 14 * WIDTH + 88, "YES", small_set, small[0], 5, 7, yes ? 0 : DIM);
    text(to + 25 * WIDTH + 31, "PRESS START", small_set, small[0], 5, 7, DIM);
    if (!left) return;
    c[0] = '0' + (left == 10 ? 1 : left);
    c[1] = left == 10 ? '0' : 0;
    c[2] = 0;
    text(to + 14 * WIDTH + MIDDLE - (left == 10 ? 6 : 3), c, small_set, small[0], 5, 7, BRIGHT);
}

static void click(const volatile u16 *sound)
{
    if (*sound) game(*sound, 0, 0, head.play);
}

/* in the page's own thread: 0 when the page is the game's own business */
__attribute__((used)) static u32 on_page(void)
{
    u32 was, now, yes = 1, left, gone, since = *head.tick;
    if (S->mark != MARK || !S->question) return 0;
    *head.start = 0;
    was = game(0, 0, 0, head.flippers);
    for (;;) {
        now = game(0, 0, 0, head.flippers);
        if (now & ~was & 1) { yes = 0; since = *head.tick; click(head.left); }
        if (now & ~was & 2) { yes = 1; since = *head.tick; click(head.right); }
        was = now;
        if (*head.start) { click(head.select); S->yes = yes; break; }
        for (left = NO_ANSWER, gone = *head.tick - since; left && gone >= SECOND; left--) gone -= SECOND;
        if (!left) break;
        draw(yes, left <= 10 ? left : 0);
        if (!(game(1, 0, 0, head.flip) & 0xff)) sleep(1);   /* it has slept a tick when it could show it */
    }
    *head.start = 0;
    return 1;
}

/* no answer is a No */
static u32 agreed(void)
{
    u32 k;
    S->yes = 0;
    S->question = 1;
    for (k = 0; k < 600 && !game(head.page, 0, 0, head.open); k++) sleep(1);
    if (k < 600) while (game(head.page, 0, 0, head.is_open) & 0xff) sleep(1);
    S->question = 0;
    return S->yes;
}

static void post(u32 event)
{
    u32 details[4];                                         /* a place in the list, whose; its score */
    details[0] = 1 << 16;
    details[1] = details[2] = details[3] = 0;
    game(event, (u32)details, 0, head.post);
}

/* What plays while letters are typed. Some games start that music when they say letters are about to be typed; the
 * others start it two events before, when they name the high scorer, and only say a line now. A line is all the
 * function listening then does: mov r0, #sound; push {lr}; bl play */
static u32 music(void)                                      /* 1: the cue for the letters is given too */
{
#ifdef TUNE
    game(head.typing, 0, 0, head.play);                     /* Wheel of Fortune has neither: one of its tunes, by number */
    return 1;
#else
    const u32 *heard = head.listeners[head.typing], *does = heard ? (const u32 *)heard[0] : 0;
    u32 early = !heard || (does && does[1] == 0xe92d4000 && does[2] >> 24 == 0xeb);
    post(early ? head.typing - 2 : head.typing);
    return !early;
#endif
}

/* from the match's hook in sam_feed.c: 1 to send the scores */
__attribute__((used)) static u32 letters(void)
{
    u32 i, said = music(), yes = agreed();
    for (i = 0; yes && i < S->n; i++) {
        if (S->asked[i]) continue;
        if (!said) { post(head.typing); said = 1; }
        ask(i);
    }
    post(head.typed);
    return yes;
}

__asm__(
"   .section .text.0, \"ax\"\n   .arm\n   .globl head\n   .hidden head\n"
"head:\n"
"   .word 0x4b534146, _end, h_page - head, letters - head\n"
"   .space 124 - 16\n"
"h_page:   push {r0-r3, ip, lr}\n   bl on_page\n   cmp r0, #0\n   pop {r0-r3, ip, lr}\n   bxne lr\n"
"   ldr pc, [pc, #-4]\n   .word 0\n"
GAME
"   .text\n");
_Static_assert(sizeof(struct head) == 124, "the space left for it above");
