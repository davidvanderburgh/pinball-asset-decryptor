/* input.h - the menu's buttons, from one of two backends.
 *
 *   hw     the machine: node bus 0x11 scans of node 8 (flippers) and node 1
 *          (START, bit 11, and the lockdown-bar Action button, bit 2 - one
 *          reply carries both) over /dev/ttymxc1, plus the node-0 cabinet
 *          word over /dev/spidev1.0 (Service Select/Plus/Minus/Back).
 *   padsw  the emulator: the rig's keyboard channel file (PAD_SW_SHM),
 *          switch ids resolved from the title's switch_list.txt.
 *
 * Both backends sample raw levels and feed input_sample(); the shared
 * debouncer turns two agreeing samples into a state and each press edge into
 * one event. Releases produce no event.
 *
 * EV_ACTION is the button on the lockdown bar ("Action Button" on the newer
 * lists, "LOCKDOWN BUTTON" on the older ones). It is its own event so the
 * '[select] key:' line names the button that was actually pressed; the menu
 * treats it exactly as EV_START.
 *
 * input_has() says whether a key can EVER fire on this backend. hw reads its
 * wires directly, so every key is possible there; padsw needs a switch id and
 * has none for a key this title's list does not carry. The menu asks so its
 * footer promises only the buttons that exist.
 */
#ifndef CODESELECT_INPUT_H
#define CODESELECT_INPUT_H
#include <pthread.h>

enum sel_event {
    EV_NONE = 0,
    EV_LEFT, EV_RIGHT, EV_START, EV_ACTION, EV_SELECT, EV_PLUS, EV_MINUS, EV_BACK,
    EV_COUNT
};
#define KEY_COUNT (EV_COUNT - 1)      /* keys are events minus EV_NONE */
#define KEY_OF(ev) ((ev) - 1)
/* RAW EVENTS (jjpio --learn): a frame bit that is NOT one of the menu's
 * buttons changed.  Coded above EV_COUNT so the queue carries them as they
 * are: EV_RAW_BASE + (byte * 8 + bit) * 2 + pressed.  Never a key. */
#define EV_RAW_BASE 1000
#define EV_RAW(byte, bit, pressed) (EV_RAW_BASE + ((byte) * 8 + (bit)) * 2 + ((pressed) ? 1 : 0))

struct input_cfg {
    const char *nodebus;      /* hw: tty device */
    const char *spi;          /* hw: spidev, or "none" */
    int preamble_full;        /* hw: also replay the game's write-only frames */
    /* hw: START's node and bit (node 0 = the default, node 1 bit 11; the Home
     * Editions have no node 1 and put it on node 8, PAD-2217), and whether
     * the cabinet has no Action button (node 1 bit 2 is then never read) */
    int start_node, start_bit;
    int no_action;
    const char *padsw;        /* padsw: the 4096-byte shared file */
    const char *tables;       /* padsw: switch_list.txt, may be missing */
    /* jjpio (a JJP machine, input_jjpio.c): the I/O board node, or NULL for
     * the built-in list; the five cabinet buttons LEFT, RIGHT, START, PLUS
     * (Volume+) and MINUS (Volume-) as a frame byte and bit (byte -1 = the
     * defaults: jjpcrt's positions, and the device table's for the volume
     * pair); and whether to log the cabinet bytes whenever they change
     * (--learn) */
    const char *jjpio;
    int jjp_byte[5], jjp_bit[5];
    int jjp_byte2[5], jjp_bit2[5];   /* a second place for each (byte -1 = none) */
    int jjp_learn;
    /* pipe: also ACTION, SELECT, PLUS, MINUS and BACK (the app's test card preview,
     * PAD-2726); 0 = only the three a Dutch Pinball machine has */
    int pipe_all;
    /* fast (a Barrels of Fun machine, input_fast.c, PAD-342): the FAST NET
     * port, or NULL to probe /dev/ttyACM*; the LEFT, RIGHT and START buttons
     * as switch numbers in the Neuron's SA: reply (-1 = the defaults:
     * Labyrinth's), and a second switch for each (-1 = none).  --learn is
     * jjp_learn above, one flag for both boards. */
    const char *fast;
    int fast_sw[3], fast_sw2[3];
};

struct input;
struct input_ops {
    void (*poll)(struct input *in, long long now_ms);   /* sample, feed input_sample; now_ms = sel_now_ms() */
    void (*close)(struct input *in);
};

struct input {
    const struct input_ops *ops;
    /* a backend that samples on ITS OWN THREAD (hw) sets threaded: input_poll
     * then only dequeues, under lock, and never calls ops->poll */
    int threaded;
    /* input_thread()'s own: a backend whose poll() is all it has */
    pthread_t own_th;
    int own;
    volatile int own_stop;
    pthread_mutex_t lock;     /* the event queue: a sampling thread queues, the menu dequeues */
    int last[KEY_COUNT], count[KEY_COUNT], stable[KEY_COUNT];
    /* can this key ever fire? 1 for every key until a backend says otherwise
     * (padsw clears the ones its switch list does not name). May change
     * mid-run: padsw resolves its table a couple of seconds in. */
    int present[KEY_COUNT];
    int evq[32];
    int evw, evr;
};

void input_base_init(struct input *in, const struct input_ops *ops);
void input_sample(struct input *in, int key, int pressed);
/* have ops->poll called every few ms on a thread of its own, so a tap is never lost to a slow
 * picture (the menu itself looks once a picture).  The last thing an open() does.  No thread:
 * the menu goes on looking, as before */
void input_thread(struct input *in);
void input_raw(struct input *in, int code);           /* queue an EV_RAW() code (jjpio --learn) */
/* look at the buttons and queue what they did, without taking an event: for a long stretch of
 * drawing, so a tap shorter than it is still seen (a thread that samples by itself needs none) */
void input_look(struct input *in, long long now_ms);
int  input_poll(struct input *in, long long now_ms);   /* next event or EV_NONE */
int  input_has(const struct input *in, int ev);        /* 0 = ev can never arrive */
/* is the key held DOWN right now (its debounced level)?  The settings screens
 * repeat a held flipper (PAD-307); a sampling thread writes the level, and an
 * int read is all this is */
int  input_held(const struct input *in, int ev);
void input_close(struct input *in);
const char *input_event_name(int ev);

struct input *input_hw_open(const struct input_cfg *cfg);
struct input *input_padsw_open(const struct input_cfg *cfg);
/* jjpio: a JJP machine's cabinet buttons off /dev/jjpio (input_jjpio.c);
 * only in the JJP build - the Stern build does not link it */
struct input *input_jjpio_open(const struct input_cfg *cfg);
/* fast: a BOF machine's cabinet buttons off its FAST Neuron (input_fast.c);
 * only in the BOF build */
struct input *input_fast_open(const struct input_cfg *cfg);
/* pipe: LEFT / RIGHT / START as "sw L|R|S 1|0" lines on standard input -
 * a Dutch Pinball machine, from dpprocsw (input_pipe.c, PAD-853) */
struct input *input_pipe_open(const struct input_cfg *cfg);
/* has standard input ended (the writer closed it or is gone)? */
int  input_pipe_ended(void);
/* hw only - no-ops on every other backend (they return -1 / do nothing):
 *   input_hw_bridge  sends the CPU board's bridge MCU a one-argument command
 *                    ({cmd, 01, arg}, write-only, like the game's 0x59ebac)
 *                    and reads the `0a 00` status back; returns status[0]
 *                    (bit 0 present, bit 1 = audio section initialized) or -1
 *   input_hw_amp_mute  bits 2|5 of the cabinet word (SPI tx[7]), the game's
 *                    amplifier mute; sent at once when the SPI is open */
int  input_hw_bridge(struct input *in, unsigned char cmd, unsigned char arg);
void input_hw_amp_mute(struct input *in, int mute);
/* Does this title's switch list give the lockdown-bar Action button an id?
 * The same resolution input_padsw_open() does, without opening anything else -
 * --snapshot runs no input backend but must draw the footer the live menu
 * will. 0 when the list is missing, unreadable, or has no such row. */
int  input_padsw_has_action(const char *tables);

#endif
