/* jjpshm.h - the one definition of the shared block between the hardware shim
 * and whatever is driving it (a UI, a test script, the GUI panel).
 *
 * Both sides include THIS file.  The Spike 2 rig's hardest-won rule is that two
 * places must never define the same fact; the Python side reads the layout from
 * here rather than restating it (see jjpsw.py, which parses these constants).
 */

#ifndef JJPSHM_H
#define JJPSHM_H

#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define JJP_SHM_DEFAULT_NAME "/jjp_switches"
/* "JJP6".  Bumped whenever the layout changes, so a stale block from an older
 * build REINITIALISES instead of being read at the wrong offsets:
 *   JJP1 -> JJP2  the IN region grew from the 16-byte matrix to the whole frame
 *   JJP2 -> JJP3  per-OUT-bit rising-edge counters (out_rise), and the direct
 *                 region now idles at 0xff rather than 0 (polarity, below)
 *   JJP3 -> JJP4  PAD-1925: per-OUT-bit timing (rise/fall/pulse/high time and
 *                 a 32-write history, so pulse, hold and PWM duty are told
 *                 apart), a row per LilyPad and stepper UNIT, IN frames for
 *                 the boards other than IO/CAB, and the recording ring.
 *                 Everything new sits AFTER write_count, so the old offsets
 *                 are unchanged.
 *   JJP4 -> JJP5  PAD-1924: the last frame of every LED PAGE (led_pages) and
 *                 a write counter per page (led_page_count), appended after
 *                 the recording ring so every JJP4 offset stays where it was.
 *   JJP5 -> JJP6  PAD-1973: the last frame of every page of every LilyPad
 *                 UNIT (lily_pages) and a counter per page, appended after
 *                 led_pages.  Every LilyPad unit sends the same page ids, so
 *                 led_pages, keyed by board only, mixes them up.
 */
#define JJP_SHM_MAGIC   0x4a4a5036u          /* "JJP6" */
#define JJP_SHM_VERSION 6

/* Board ids.  Order is ours, not JJP's - it only indexes our own out[] rows. */
enum {
    JJP_BOARD_IO = 0,
    JJP_BOARD_LED,
    JJP_BOARD_ACC,
    JJP_BOARD_CAB,
    JJP_BOARD_TOP,
    JJP_BOARD_TOP2,
    JJP_BOARD_LILY,
    JJP_BOARD_STEP,
    JJP_BOARD_COUNT
};

/* The IN frame is 64 bytes and the game reads switches from ALL of it, not just
 * the playfield matrix.  Measured from the live Switch objects (swdump.py):
 *
 *     bytes  0..3   direct / cabinet switches - start, flippers, coins, the
 *                   coin-door menu buttons, slam/plumb tilt (dswitch_*)
 *     bytes  4..19  the 128-switch playfield matrix (switch_*), LSB first,
 *                   switch_NNN -> byte 4 + (N-1)/8, bit 1 << ((N-1)%8).
 *                   DERIVED AND VERIFIED - re-checked on every swdump.py run.
 *     bytes 20..36  stepper / topper switches (stepswit*, tswitch_*)
 *
 * So the driver hands the game one whole frame (in_frame below) rather than
 * only the matrix.  Filling only 4..19 is why start/flippers/coins were dead:
 * the game read bytes 0..3 as permanently open.
 */
#define JJP_MATRIX_FIRST_BYTE 4
#define JJP_MATRIX_BYTES      16
#define JJP_MATRIX_SWITCHES   128
#define JJP_DIRECT_FIRST_BYTE 0
#define JJP_DIRECT_BYTES      4
#define JJP_FRAME_LEN         64

/* THE FRAME IS MIXED POLARITY, AND THE SPLIT IS EXACTLY THE REGIONS ABOVE.
 *
 * Measured 2026-08-20 against the game's OWN Switch objects (offset 62 is the
 * game's live view; polarity.py drove the frame and read all 296 of them back):
 *
 *     bytes  0..3   direct / cabinet   ACTIVE LOW   32 of 32   bit CLEAR = closed
 *     bytes  4..19  playfield matrix   ACTIVE HIGH  128 of 128 bit SET   = closed
 *     bytes 20..36  stepper / topper   ACTIVE HIGH  136 of 136 bit SET   = closed
 *
 * That is ordinary hardware: the cabinet buttons are pull-ups shorted to ground
 * when pressed, while the matrix is scanned active-high.
 *
 * SO AN ALL-ZERO FRAME IS NOT AN IDLE FRAME.  With bytes 0..3 zeroed the game
 * reads every cabinet switch as CLOSED - both flippers held, all four menu
 * buttons held, five coin switches shorted, and the plumb-bob tilt made.  A
 * machine tilted with Start already down has no press edge left to give, which
 * is why the Start key did nothing until this was measured.  The block must
 * therefore come up at JJP_DIRECT_IDLE, not at zero.
 *
 * (An earlier note in this file claimed the whole frame was active high, on the
 * strength of an experiment that drove 0xff into bytes 0..3 and opened the coin
 * door.  That experiment was right and its READING was backwards: 0xff is every
 * cabinet switch OPEN, door included.)
 */
#define JJP_DIRECT_IDLE       0xff

/* LED boards write 64-byte PAGES: bytes 0..62 are the payload (RGB triplets,
 * full scale 0x80) and byte 63 is the page id, 0x80 | page number.  The game
 * cycles about 11 pages some 2,000 times a second, so the single out[] frame
 * per board only ever holds whichever page came last, and a reader saw one
 * page per look.  led_pages keeps the last frame of EVERY page instead, so one
 * read of the block is the whole LED state.  32 slots is room to spare: the
 * most any title has been seen to use is 11 per board. */
#define JJP_LED_PAGES         32
#define JJP_LED_PAGE_FLAG     0x80
#define JJP_LED_PAYLOAD       63

/* Boards that come as up to sixteen numbered UNITS (/dev/jjplp1NN,
 * /dev/jjpstep1NN).  Their out[] row above holds whichever unit wrote last;
 * unit_out below keeps every unit apart. */
enum { JJP_UNIT_LILY = 0, JJP_UNIT_STEP, JJP_UNIT_KINDS };
#define JJP_UNIT_MAX 16
/* Pages kept per LilyPad unit (JJP6).  Godfather sends 19 per unit. */
#define JJP_LILY_PAGES 32
#define JJP_OUT_BITS (JJP_FRAME_LEN * 8)

/* HOW THE GAME DRIVES A COIL (read out of the game, PAD-1925; see DEVICES.md).
 * Every coil is ONE bit of the IO board's OUT frame, and the IO board has no
 * PWM or rule command of its own: the driver is a plain 64-byte frame pipe.
 * Hold and PWM are done by the game, writing the frame about every 1 ms and
 * setting the bit from a 32-step pattern (coil_duty_table: pattern k has k of
 * its 32 bits set, spread out evenly).  So:
 *
 *   pulse      the bit high for the coil's pulse time, then low
 *   hold/PWM   the bit toggling write by write; duty = bits high / 32
 *   dual duty  a full-on pulse, then the hold pattern (flippers)
 *
 * The per-bit timing below is what tells those apart without polling fast:
 * out_ring keeps the board's last 32 frames, so the bits of one coil across
 * them, counted and divided by 32, ARE the game's own duty step while it
 * writes each tick.  Times are CLOCK_MONOTONIC microseconds, low 32 bits (wraps every 71
 * minutes: take differences, never compare absolutes).  jjpsw.py's
 * decode_out_bit() turns them into off / pulse(ms) / hold(duty). */
#define JJP_HIST_WRITES 32

/* The recording ring (jjprec.py record / replay).  Off unless rec_on is set,
 * so a run that is not recording pays nothing.  Every writer (the shim, each
 * CUSE daemon) claims a slot with an atomic add on rec_head and publishes it by
 * storing seq = slot + 1 last; a reader takes a slot only while seq matches. */
#define JJP_REC_SLOTS 8192
enum { JJP_REC_OUT = 0, JJP_REC_IN = 1 };
struct jjp_rec {
    unsigned int seq;          /* slot number + 1 once complete, 0 while written */
    unsigned int t_us;         /* CLOCK_MONOTONIC us, low 32 bits */
    unsigned char kind;        /* JJP_REC_OUT: a frame the game wrote;
                                * JJP_REC_IN: a frame the game read that
                                * differs from the last one it read there */
    unsigned char board;       /* JJP_BOARD_* */
    unsigned char unit;        /* LilyPad / stepper unit, else 0 */
    unsigned char len;         /* bytes of data used (<= JJP_FRAME_LEN) */
    unsigned char data[JJP_FRAME_LEN];
};

struct jjp_shm {
    unsigned int magic;
    unsigned int version;
    unsigned int game_pid;

    /* Driver -> game.  The WHOLE 64-byte IN frame, in the game's own polarity
     * per region (see JJP_DIRECT_IDLE above - it is NOT "set = closed"
     * everywhere).  Written by the UI, copied verbatim into every read() of the
     * IO board (and the CAB board, since which one carries a given cabinet
     * switch is not known and serving both costs nothing).  Addressed by
     * absolute frame byte/bit, so a switch anywhere in the frame - direct,
     * matrix or mech - has a route. */
    volatile unsigned char in_frame[JJP_FRAME_LEN];

    /* Game -> driver.  Last OUT frame per board: coil drives, lamp pages. */
    volatile unsigned char out[JJP_BOARD_COUNT][JJP_FRAME_LEN];

    /* Coils are PULSES, not levels.  A 30 ms slingshot falls between UI polls
     * about half the time, so the shim publishes a monotonic change counter
     * per board and the UI must read EDGES from it, never sample out[] and
     * call it state.  This is the same mistake the Spike 2 rig made once with
     * its coil view. */
    volatile unsigned int out_changes[JJP_BOARD_COUNT];

    /* Per-BIT rising-edge counter for the OUT frames, wrapping at 256.
     *
     * out_changes above says only "this board changed", which is enough to
     * light an activity meter and useless for answering "did the trough eject
     * just fire".  A coil IS one bit: coil_vuk_trough is IO byte 1 bit 4, and
     * the game drives it for the 32 ms its own Coil object asks for (swdump.py
     * decodes that).  A reader polling at any sane rate would miss a 32 ms
     * pulse most of the time, so the shim counts the 0->1 edges as it writes
     * them and a reader compares counters.  A counter cannot be missed, only
     * coalesced - which is the same trade the Spike 2 rig's coil_publish()
     * makes, for the same reason.
     *
     * Index with JJP_RISE_INDEX; a wrapping unsigned char is enough because
     * readers only ever ask "different from last time?". */
    volatile unsigned char out_rise[JJP_BOARD_COUNT][JJP_FRAME_LEN * 8];

    volatile unsigned int read_count;
    volatile unsigned int write_count;

    /* ---- JJP4 (PAD-1925) ------------------------------------------------ */

    /* Per OUT bit, per board row (index JJP_RISE_INDEX).  See "HOW THE GAME
     * DRIVES A COIL" above. */
    volatile unsigned int out_write_us[JJP_BOARD_COUNT];          /* last write */
    volatile unsigned int out_rise_us[JJP_BOARD_COUNT][JJP_OUT_BITS];  /* last 0->1 */
    volatile unsigned int out_fall_us[JJP_BOARD_COUNT][JJP_OUT_BITS];  /* last 1->0 */
    volatile unsigned int out_pulse_us[JJP_BOARD_COUNT][JJP_OUT_BITS]; /* last high run */
    volatile unsigned int out_high_us[JJP_BOARD_COUNT][JJP_OUT_BITS];  /* total high,
                                * closed runs only: add (now - rise) while high */
    /* The board's last JJP_HIST_WRITES frames: slot (out_ring_n - 1) % 32 is
     * the newest.  out_ring_n counts writes (out_write_us is the newest's time). */
    volatile unsigned int out_ring_n[JJP_BOARD_COUNT];
    volatile unsigned char out_ring[JJP_BOARD_COUNT][JJP_HIST_WRITES][JJP_FRAME_LEN];

    /* Every LilyPad / stepper unit's own last OUT frame and write counter. */
    volatile unsigned char unit_out[JJP_UNIT_KINDS][JJP_UNIT_MAX][JJP_FRAME_LEN];
    volatile unsigned int unit_writes[JJP_UNIT_KINDS][JJP_UNIT_MAX];
    volatile unsigned int unit_write_us[JJP_UNIT_KINDS][JJP_UNIT_MAX];

    /* Driver -> game IN frames for everything that is not IO/CAB (those read
     * in_frame).  All zero = what every such board read before JJP4, so a
     * driver that never writes here changes nothing.  This is where a stepper
     * board's position / home / limit report goes once its layout is known. */
    volatile unsigned char unit_in[JJP_UNIT_KINDS][JJP_UNIT_MAX][JJP_FRAME_LEN];
    volatile unsigned char board_in[JJP_BOARD_COUNT][JJP_FRAME_LEN];

    /* Recording (jjprec.py).  rec_on: the recording's session id (non-zero)
     * while a recorder drains the ring, 0 otherwise. */
    volatile unsigned int rec_on;
    volatile unsigned int rec_head;          /* slots claimed so far */
    struct jjp_rec rec_ring[JJP_REC_SLOTS];

    /* ---- JJP5 (PAD-1924) ------------------------------------------------ */

    /* Per LED page: how many times the game has written it (wrapping), then
     * its last 64-byte frame, id byte included.  A page whose counter is
     * still 0 has never been written.  Every board but IO is recorded,
     * CAB included; see jjp_led_page_store(). */
    volatile unsigned int led_page_count[JJP_BOARD_COUNT][JJP_LED_PAGES];
    volatile unsigned char led_pages[JJP_BOARD_COUNT][JJP_LED_PAGES][JJP_FRAME_LEN];

    /* ---- JJP6 (PAD-1973) ------------------------------------------------ */

    /* The same per page, for every LilyPad UNIT apart: Godfather's hot
     * rails, back panel and cabinet strips.  See jjp_lily_page_store(). */
    volatile unsigned int lily_page_count[JJP_UNIT_MAX][JJP_LILY_PAGES];
    volatile unsigned char lily_pages[JJP_UNIT_MAX][JJP_LILY_PAGES][JJP_FRAME_LEN];
};

/* (frame byte, bit NUMBER 0..7) -> index into one board's out_rise row. */
#define JJP_RISE_INDEX(fb, bitno) ((fb) * 8 + (bitno))

/* The idle IN frame: every cabinet switch open, everything else open too.
 * Used wherever the block is created or reset, so a game that comes up before
 * any UI does not see a machine with every button jammed. */
static inline void jjp_in_frame_idle(volatile unsigned char *f)
{
    int i;
    for (i = 0; i < JJP_FRAME_LEN; i++)
        f[i] = (i >= JJP_DIRECT_FIRST_BYTE
                && i < JJP_DIRECT_FIRST_BYTE + JJP_DIRECT_BYTES)
               ? JJP_DIRECT_IDLE : 0;
}

/* Keep one OUT frame in its LED page slot, if it is an LED page.  Both
 * writers (the LD_PRELOAD shim and the CUSE daemon) call this, so the rule for
 * what counts as a page lives in one place.  IO frames are coil traffic,
 * never pages, and are skipped; so is anything whose last byte lacks the 0x80
 * page flag or names a page past JJP_LED_PAGES.  CAB is kept: its switches
 * come IN, and what the game writes OUT to it is the cabinet LED pages
 * (led_cab_realtime, channels 801 on - Guns N' Roses sends 29; PAD-1927).
 * A title with no cabinet LEDs (Wonka) writes nothing to CAB at all. */
static inline void jjp_led_page_store(struct jjp_shm *s, int board,
                                      const unsigned char *frame, size_t n)
{
    unsigned char id;
    unsigned int page;
    int i;
    if (!s || board < 0 || board >= JJP_BOARD_COUNT
        || board == JJP_BOARD_IO || n < JJP_FRAME_LEN)
        return;
    id = frame[JJP_FRAME_LEN - 1];
    if (!(id & JJP_LED_PAGE_FLAG))
        return;
    page = id & (unsigned char)~JJP_LED_PAGE_FLAG;
    if (page >= JJP_LED_PAGES)
        return;
    for (i = 0; i < JJP_FRAME_LEN; i++)
        s->led_pages[board][page][i] = frame[i];
    s->led_page_count[board][page]++;
}

/* Keep one LilyPad unit's OUT frame in its page slot (JJP6).  The same rule
 * as jjp_led_page_store(), keyed by unit as well, since every unit numbers
 * its pages from 0x80. */
static inline void jjp_lily_page_store(struct jjp_shm *s, int unit,
                                       const unsigned char *frame, size_t n)
{
    unsigned char id;
    unsigned int page;
    int i;
    if (!s || unit < 0 || unit >= JJP_UNIT_MAX || n < JJP_FRAME_LEN)
        return;
    id = frame[JJP_FRAME_LEN - 1];
    if (!(id & JJP_LED_PAGE_FLAG))
        return;
    page = id & (unsigned char)~JJP_LED_PAGE_FLAG;
    if (page >= JJP_LILY_PAGES)
        return;
    for (i = 0; i < JJP_FRAME_LEN; i++)
        s->lily_pages[unit][page][i] = frame[i];
    s->lily_page_count[unit][page]++;
}

/* The one ioctl the LilyPad and stepper drivers take (jjp_int_lily.ko /
 * jjp_int_step.ko): it returns the board's 16-bit USB revision (bcdDevice) as
 * the call's value.  No other request exists on any JJP board, so no motor,
 * stepper or servo command travels by ioctl: all of them are in the 64-byte
 * write() frames.  The game reads this to decide whether the board's firmware
 * is current; a fake board answers JJP_BOARD_REV (default 0). */
#define JJP_IOCTL_REVISION 0x6465

static inline int jjp_board_rev(void)
{
    const char *v = getenv("JJP_BOARD_REV");
    int n = 0;
    if (v && v[0] == '0' && (v[1] == 'x' || v[1] == 'X')) {
        for (v += 2; *v; v++) {
            int d = (*v >= '0' && *v <= '9') ? *v - '0'
                  : (*v >= 'a' && *v <= 'f') ? *v - 'a' + 10
                  : (*v >= 'A' && *v <= 'F') ? *v - 'A' + 10 : -1;
            if (d < 0)
                break;
            n = n * 16 + d;
        }
    } else if (v) {
        for (; *v >= '0' && *v <= '9'; v++)
            n = n * 10 + (*v - '0');
    }
    return n & 0xffff;
}

/* Which unit row a board has, or -1 for a board that comes singly. */
static inline int jjp_unit_kind(int board)
{
    return board == JJP_BOARD_LILY ? JJP_UNIT_LILY
         : board == JJP_BOARD_STEP ? JJP_UNIT_STEP : -1;
}

/* The unit number in a device name's digits: jjplp100..jjplp115 -> 0..15
 * (the rig's names), jjplp0..15 -> 0..15.  Decimal, hand-rolled for the same
 * glibc reason as the shim's hex2(). */
static inline int jjp_unit_of(const char *digits)
{
    int n = 0, any = 0;
    for (; *digits >= '0' && *digits <= '9'; digits++, any = 1)
        n = n * 10 + (*digits - '0');
    if (!any)
        return 0;
    if (n >= 100)
        n -= 100;
    return n & (JJP_UNIT_MAX - 1);
}

static inline unsigned int jjp_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (unsigned int)((unsigned long long)ts.tv_sec * 1000000ull
                          + (unsigned long long)ts.tv_nsec / 1000ull);
}

/* Put one frame into the recording ring, if a recorder is on. */
static inline void jjp_rec_push(struct jjp_shm *s, int kind, int board,
                                int unit, const unsigned char *buf, size_t n,
                                unsigned int now)
{
    if (!s->rec_on)
        return;
    unsigned int slot = __atomic_fetch_add(&s->rec_head, 1u, __ATOMIC_ACQ_REL);
    struct jjp_rec *r = &s->rec_ring[slot % JJP_REC_SLOTS];
    __atomic_store_n(&r->seq, 0u, __ATOMIC_RELEASE);
    if (n > JJP_FRAME_LEN)
        n = JJP_FRAME_LEN;
    r->t_us = now;
    r->kind = (unsigned char)kind;
    r->board = (unsigned char)board;
    r->unit = (unsigned char)unit;
    r->len = (unsigned char)n;
    memcpy(r->data, buf, n);
    __atomic_store_n(&r->seq, slot + 1u, __ATOMIC_RELEASE);
}

/* One OUT frame the game wrote to BOARD (UNIT for a LilyPad / stepper),
 * published the one way both drivers share: the board's out[] row with its
 * change / rising-edge counters and per-bit timing, the unit's own row, and
 * the recording ring.  jjpblock.py's out_publish() is its Python twin, which
 * jjprec.py's replay uses. */
static inline void jjp_out_publish(struct jjp_shm *s, int board, int unit,
                                   const unsigned char *buf, size_t n,
                                   unsigned int now)
{
    if (board < 0 || board >= JJP_BOARD_COUNT)
        return;
    if (n > JJP_FRAME_LEN)
        n = JJP_FRAME_LEN;
    volatile unsigned char *dst = s->out[board];
    volatile unsigned char *rise = s->out_rise[board];
    /* Coils are PULSES.  A UI that samples a level will miss a 32 ms trough
     * eject most of the time, so publish counters and let readers take
     * edges: out_changes per board for an activity meter, out_rise per BIT
     * so "which coil fired" is answerable at all, and the timing per bit so
     * a 30 ms pulse and a 25% hold are told apart. */
    for (size_t i = 0; i < n; i++) {
        unsigned char was = dst[i], nb = buf[i];
        if (was != nb) {
            s->out_changes[board]++;
            unsigned char diff = (unsigned char)(was ^ nb);
            for (int b = 0; diff; b++, diff >>= 1) {
                if (!(diff & 1u))
                    continue;
                int k = JJP_RISE_INDEX((int)i, b);
                if ((nb >> b) & 1u) {
                    rise[k]++;
                    s->out_rise_us[board][k] = now;
                } else {
                    unsigned int run = now - s->out_rise_us[board][k];
                    s->out_fall_us[board][k] = now;
                    s->out_pulse_us[board][k] = run;
                    s->out_high_us[board][k] += run;
                }
            }
        }
        dst[i] = nb;
    }
    {
        unsigned int slot = s->out_ring_n[board] % JJP_HIST_WRITES;
        memcpy((void *)s->out_ring[board][slot], (const void *)dst, JJP_FRAME_LEN);
        s->out_ring_n[board]++;
    }
    s->out_write_us[board] = now;
    int kind = jjp_unit_kind(board);
    if (kind >= 0 && unit >= 0 && unit < JJP_UNIT_MAX) {
        memcpy((void *)s->unit_out[kind][unit], buf, n);
        s->unit_writes[kind][unit]++;
        s->unit_write_us[kind][unit] = now;
    }
    /* And the page slot, so a reader gets every LED page, not just
     * the one that happened to come last (JJP5). */
    jjp_led_page_store(s, board, buf, n);
    if (board == JJP_BOARD_LILY)
        jjp_lily_page_store(s, unit, buf, n);
    s->write_count++;
    jjp_rec_push(s, JJP_REC_OUT, board, kind >= 0 ? unit : 0, buf, n, now);
}

/* The IN frame the game reads from BOARD / UNIT, into FRAME. */
static inline void jjp_in_serve(struct jjp_shm *s, int board, int unit,
                                unsigned char *frame)
{
    int kind = jjp_unit_kind(board);
    if (board == JJP_BOARD_IO || board == JJP_BOARD_CAB)
        memcpy(frame, (const void *)s->in_frame, JJP_FRAME_LEN);
    else if (kind >= 0 && unit >= 0 && unit < JJP_UNIT_MAX)
        memcpy(frame, (const void *)s->unit_in[kind][unit], JJP_FRAME_LEN);
    else if (board >= 0 && board < JJP_BOARD_COUNT)
        memcpy(frame, (const void *)s->board_in[board], JJP_FRAME_LEN);
    else
        memset(frame, 0, JJP_FRAME_LEN);
}

/* Record an IN frame the game just read, when it differs from the last one
 * this process recorded for that board / unit in this recording.  LAST and
 * SESSION are the caller's own copy; a new recording (a new rec_on value)
 * always gets the first frame, changed or not. */
static inline void jjp_in_record(struct jjp_shm *s, int board, int unit,
                                 const unsigned char *frame,
                                 unsigned char *last, unsigned int *session)
{
    unsigned int on = s->rec_on;
    if (!on)
        return;
    if (*session == on && !memcmp(last, frame, JJP_FRAME_LEN))
        return;
    memcpy(last, frame, JJP_FRAME_LEN);
    *session = on;
    jjp_rec_push(s, JJP_REC_IN, board, jjp_unit_kind(board) >= 0 ? unit : 0,
                 frame, JJP_FRAME_LEN, jjp_now_us());
}

#endif /* JJPSHM_H */
