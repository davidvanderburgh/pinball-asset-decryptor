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

#define JJP_SHM_DEFAULT_NAME "/jjp_switches"
/* "JJP4".  Bumped whenever the layout changes, so a stale block from an older
 * build REINITIALISES instead of being read at the wrong offsets:
 *   JJP1 -> JJP2  the IN region grew from the 16-byte matrix to the whole frame
 *   JJP2 -> JJP3  per-OUT-bit rising-edge counters (out_rise), and the direct
 *                 region now idles at 0xff rather than 0 (polarity, below)
 *   JJP3 -> JJP4  the last frame of every LED PAGE (led_pages) and a write
 *                 counter per page (led_page_count), appended at the end so
 *                 every older offset stays where it was
 */
#define JJP_SHM_MAGIC   0x4a4a5034u          /* "JJP4" */
#define JJP_SHM_VERSION 4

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

    /* JJP4.  Per LED page: how many times the game has written it (wrapping),
     * then its last 64-byte frame, id byte included.  A page whose counter is
     * still 0 has never been written.  Only the LED-type boards (not IO, not
     * CAB) are recorded; see jjp_led_page_store(). */
    volatile unsigned int led_page_count[JJP_BOARD_COUNT][JJP_LED_PAGES];
    volatile unsigned char led_pages[JJP_BOARD_COUNT][JJP_LED_PAGES][JJP_FRAME_LEN];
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
 * what counts as a page lives in one place.  IO and CAB frames are coil and
 * switch traffic, never pages, and are skipped; so is anything whose last byte
 * lacks the 0x80 page flag or names a page past JJP_LED_PAGES. */
static inline void jjp_led_page_store(struct jjp_shm *s, int board,
                                      const unsigned char *frame, size_t n)
{
    unsigned char id;
    unsigned int page;
    int i;
    if (!s || board < 0 || board >= JJP_BOARD_COUNT
        || board == JJP_BOARD_IO || board == JJP_BOARD_CAB
        || n < JJP_FRAME_LEN)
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

#endif /* JJPSHM_H */
