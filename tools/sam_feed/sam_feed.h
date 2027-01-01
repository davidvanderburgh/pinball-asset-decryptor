/* sam_feed.h - what the two programs of the SAM score feed share: sam_feed.c and sam_ask.c */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned u32;
typedef unsigned long long u64;

#define HIDDEN __attribute__((visibility("hidden")))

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
    u32 question, yes;
    u32 on, over, quiet, number, next, last_n;              /* live */
    u64 sent[4];
    char *w;
    char line[640];                                         /* the longest is 420, and 200 after it are looked at */
};
#define S ((struct state *)0x0107f800)
#define MARK 0x53414d46u

/* the two instructions a jump replaced go in at each `nop; nop`, and where the game goes on in the word after */
#define BACK "   .macro back\n   nop\n   nop\n   ldr pc, [pc, #-4]\n   .word 0\n   .endm\n"
#define GAME "   .globl game\n   .hidden game\n" \
    "game:     push {r4, lr}\n   mov lr, pc\n   bx r3\n   pop {r4, lr}\n   bx lr\n"
