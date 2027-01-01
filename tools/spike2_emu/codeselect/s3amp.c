/* s3amp.c - the Spike 3 cabinet's sound hardware, started the way the game starts it (PAD-2793).
 *
 * A Spike 3 cabinet's speakers hang off a TAS57xx amplifier (I2C 0x1b on /dev/i2c-10) and its
 * headphone socket off a MAX9850 (0x11).  At power-up the amplifier is held in reset, and nothing but
 * the running program ever takes it out: no kernel driver, no boot script.  A stream sent to the sound
 * card before that plays into a chip that is off, so the menu was silent.
 *
 * WHERE THE BYTES COME FROM.  Read out of the game's program and then recorded from two running games
 * (Pokemon LE 0.87 and AC/DC 0.87: every write to both chips and every change of the power pins, in
 * order, the same in both).  The program's tables are byte for byte the same in all nine programs
 * compared (those two, Transformers 0.96 and 1.00, Fallout 0.83, Star Wars 2025 LE 0.98, Star Wars ELG
 * 1.10, Walking Dead 0.95, Pokemon LE 0.88), so one sequence serves every Spike 3 machine.
 *
 *   POWER     bits 0x08, 0x20 and 0x04 of the last byte sent on the cabinet chain (/dev/spidev4.0, the
 *             chain the coin door's buttons are read from), raised in that order: 10 ms, 10 ms, 125 ms.
 *             The chain is clocked all the while, as the game does.
 *   SET UP    the oscillator trim, the register table, then the eight equalizer filters and the split
 *             between the speakers and the cabinet's woofer.  Without that split each of them would be
 *             sent the whole range.
 *   HEARD     the three channels are muted BEFORE the master volume goes to 0 dB and stay so until the
 *             stream has run for a moment (audio_alsa.c), so nothing can thump.
 *   VOLUME    the game sets its loudness on the amplifier: v 0..63 is 0.8125 v - 50 dB, half a dB a
 *             step.  The menu's 0-100 is put on that scale, so it can never be louder than the game at
 *             its own maximum, and 50 is about where a machine stands after Guided Setup.
 *   STOP      channels shut down, 10 ms, the pins down again in the game's order.
 *   NODE POWER  the same byte's 0x40 is the node boards' (input_s3bus.c raises it).  The game never
 *             makes a sound without it, so it is up before the menu is heard, and the log says so.
 *
 * THE GAME AFTERWARDS starts from its own zeros on the chain, which puts the amplifier back in reset,
 * and sets it up from nothing; the menu leaves it the same way a power-up does.
 *
 * NOTHING HERE CAN HOLD THE MENU UP.  No bus, no chip, a write refused five times: a log line, the pins
 * down again, and a silent menu.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <pthread.h>
#include <sys/ioctl.h>
#include "log.h"
#include "s3amp.h"

#define S3_I2C_DEFAULT "/dev/i2c-10"
#define AMP  0x1b
#define HP   0x11
#define PIN_RESET 0x08
#define PIN_A     0x20
#define PIN_B     0x04
#define MUTED     0xff
#define ZERO_DB   0x30

/* linux/i2c-dev.h, by hand */
struct i2c_msg { uint16_t addr, flags, len; uint8_t *buf; };
struct i2c_rdwr { struct i2c_msg *msgs; uint32_t nmsgs; };
#define I2C_RDWR 0x0707
#define I2C_M_RD 1

struct regs { uint8_t reg, n, v[20]; };

/* the register table, in the game's order */
static const struct regs SETUP[] = {
    { 0x04, 1, { 0x05 } }, { 0x11, 1, { 0xb8 } }, { 0x12, 1, { 0x60 } }, { 0x13, 1, { 0xa0 } },
    { 0x14, 1, { 0x48 } }, { 0x1a, 1, { 0x94 } }, { 0x10, 1, { 0x07 } }, { 0x1c, 1, { 0x07 } },
    { 0x20, 4, { 0x00, 0x89, 0x77, 0x72 } }, { 0x21, 4, { 0x00, 0x00, 0x42, 0x03 } },
    { 0x25, 4, { 0x01, 0x01, 0x23, 0x45 } }, { 0x50, 4, { 0x0f, 0x70, 0x80, 0x10 } },
    { 0x46, 4, { 0x00, 0x00, 0x00, 0x00 } }, { 0x0e, 1, { 0xd1 } },
    { 0x08, 1, { ZERO_DB } }, { 0x09, 1, { ZERO_DB } }, { 0x0a, 1, { ZERO_DB } },
    { 0x05, 1, { 0x8e } }, { 0x07, 1, { MUTED } },
    /* the eight equalizer filters */
    { 0x5b, 20, { 0x00,0x80,0x00,0x00, 0xff,0x01,0xa4,0x67, 0x00,0x7e,0x65,0xed, 0x00,0xfe,0x5b,0x99, 0xff,0x81,0x9a,0x13 } },
    { 0x2b, 20, { 0x00,0x80,0x00,0x00, 0xff,0x03,0x58,0x1a, 0x00,0x7c,0xd0,0xf3, 0x00,0xfc,0xa7,0xe6, 0xff,0x83,0x2f,0x0d } },
    { 0x2c, 20, { 0x00,0x80,0x00,0x00, 0xff,0x06,0xec,0x42, 0x00,0x79,0xb5,0xe2, 0x00,0xf9,0x13,0xbe, 0xff,0x86,0x4a,0x1e } },
    { 0x2d, 20, { 0x00,0x80,0x00,0x00, 0xff,0x0e,0xbf,0x84, 0x00,0x73,0xb8,0xae, 0x00,0xf1,0x40,0x7c, 0xff,0x8c,0x47,0x52 } },
    { 0x2e, 20, { 0x00,0x80,0x00,0x00, 0xff,0x20,0xd1,0xe2, 0x00,0x68,0x8e,0xd8, 0x00,0xdf,0x2e,0x1e, 0xff,0x97,0x71,0x28 } },
    { 0x2f, 20, { 0x00,0x80,0x00,0x00, 0xff,0x4c,0xac,0xe8, 0x00,0x54,0xfc,0x86, 0x00,0xb3,0x53,0x18, 0xff,0xab,0x03,0x7a } },
    { 0x58, 20, { 0x00,0x80,0x00,0x00, 0xff,0xb4,0x05,0x0f, 0x00,0x35,0xde,0xfa, 0x00,0x4b,0xfa,0xf1, 0xff,0xca,0x21,0x06 } },
    { 0x59, 20, { 0x00,0x80,0x00,0x00, 0x00,0x55,0xde,0xc3, 0x00,0x03,0xea,0xfa, 0xff,0xaa,0x21,0x3d, 0xff,0xfc,0x15,0x06 } },
    /* 250 Hz: below it to the woofer, above it to the speakers */
    { 0x5a, 20, { 0x00,0x00,0x0a,0x23, 0x00,0x00,0x14,0x46, 0x00,0x00,0x0a,0x23, 0x00,0xf9,0x8d,0xb8, 0xff,0x86,0x49,0xbc } },
    { 0x29, 20, { 0x00,0x7c,0xd0,0xff, 0xff,0x06,0x5e,0x02, 0x00,0x7c,0xd0,0xff, 0x00,0xf9,0x8d,0xb8, 0xff,0x86,0x49,0xbc } },
    /* the channels quiet, then the master at 0 dB: the channels carry the volume from here */
    { 0x08, 1, { MUTED } }, { 0x09, 1, { MUTED } }, { 0x0a, 1, { MUTED } }, { 0x07, 1, { ZERO_DB } },
    /* the tone and the woofer's filter as the game leaves them */
    { 0x5b, 20, { 0x00,0x81,0x1f,0xaa, 0xff,0x05,0x7b,0x01, 0x00,0x79,0x9e,0xd6, 0x00,0xfa,0x93,0x56, 0xff,0x85,0x4f,0xd8 } },
    { 0x2a, 20, { 0x00,0xa9,0x00,0xb0, 0xff,0x28,0x0c,0x09, 0x00,0x50,0x8e,0xdf, 0x00,0x93,0xf9,0xb1, 0xff,0xca,0x6a,0xb7 } },
};

/* the headphone chip, left at its lowest volume: the menu plays on the speakers */
static const struct regs HEADPHONES[] = {
    { 0x03, 1, { 0x31 } }, { 0x04, 1, { 0x00 } }, { 0x06, 1, { 0x00 } }, { 0x07, 1, { 0x48 } },
    { 0x08, 1, { 0x00 } }, { 0x09, 1, { 0x10 } }, { 0x0a, 1, { 0x08 } }, { 0x05, 1, { 0xfd } },
    { 0x02, 1, { 0x67 } },
};
#define COUNT(a) ((int)(sizeof(a) / sizeof *(a)))

static struct {
    pthread_mutex_t lock;             /* one caller on the bus at a time */
    pthread_t th;
    int running, joined;              /* the start thread; whether it was waited for */
    volatile int cancel;              /* s3amp_stop is waiting: go no further */
    int spi, i2c;
    int up, heard;
    uint8_t vol;                      /* the channel volume register's value */
} A = { .lock = PTHREAD_MUTEX_INITIALIZER, .spi = -1, .i2c = -1, .vol = 0x60 };

static int bus(struct i2c_msg *m, int n)
{
    struct i2c_rdwr d = { m, (uint32_t)n };
    int k;
    for (k = 0; k < 5; k++) {
        if (ioctl(A.i2c, I2C_RDWR, &d) >= 0) return 0;
        usleep(20000);
        if (A.cancel) break;
    }
    return -1;
}

static int put(int chip, const struct regs *r)
{
    uint8_t b[21];
    struct i2c_msg m = { (uint16_t)chip, 0, (uint16_t)(r->n + 1), b };
    b[0] = r->reg;
    memcpy(b + 1, r->v, r->n);
    if (bus(&m, 1) == 0) return 0;
    sel_log("amp: chip 0x%02x register 0x%02x refused (%s)", chip, r->reg, strerror(errno));
    return -1;
}

static int put1(int chip, int reg, int v)
{
    struct regs r = { (uint8_t)reg, 1, { (uint8_t)v } };
    return put(chip, &r);
}

static int get1(int chip, int reg)
{
    uint8_t a = (uint8_t)reg, v = 0;
    struct i2c_msg m[2] = { { (uint16_t)chip, 0, 1, &a }, { (uint16_t)chip, I2C_M_RD, 1, &v } };
    return bus(m, 2) < 0 ? -1 : v;
}

static int channels(int v)
{
    return put1(AMP, 0x08, v) < 0 || put1(AMP, 0x09, v) < 0 || put1(AMP, 0x0a, v) < 0 ? -1 : 0;
}

/* the chain clocked for that long, sending the pins as they stand */
static void clock_for(int ms)
{
    long long end = sel_now_ms() + ms;
    do {
        if (s3_chain_send(A.spi) < 0) usleep(1000);
    } while (sel_now_ms() < end);
}

/* the amplifier's pins down in the game's order, and the devices closed; the node boards keep theirs */
static void power_down(void)
{
    if (A.spi >= 0) {
        s3_chain_clear(PIN_RESET);
        clock_for(2);
        s3_chain_clear(PIN_B);
        clock_for(2);
        s3_chain_clear(PIN_A);
        clock_for(2);
        close(A.spi);
    }
    s3_chain_clear(PIN_RESET | PIN_A | PIN_B);
    if (A.i2c >= 0) close(A.i2c);
    A.spi = A.i2c = -1;
    A.up = A.heard = 0;
}

static int bring_up(void)
{
    const char *dev = getenv("PADSELECT_I2C");
    int k, trim = -1;
    if (!dev || !*dev) dev = S3_I2C_DEFAULT;
    A.i2c = open(dev, O_RDWR | O_CLOEXEC);
    if (A.i2c < 0) { sel_log("amp: %s: %s", dev, strerror(errno)); return -1; }
    A.spi = s3_chain_open();
    if (A.spi < 0) { sel_log("amp: the cabinet chain does not open (%s)", strerror(errno)); return -1; }
    s3_chain_set(PIN_RESET);
    clock_for(10);
    s3_chain_set(PIN_A);
    clock_for(10);
    s3_chain_set(PIN_B);
    clock_for(125);
    if (A.cancel) return -1;
    if (put1(AMP, 0x1b, 0x00) < 0) return -1;
    clock_for(50);
    for (k = 0; k < 10; k++) {
        trim = get1(AMP, 0x1b);
        if (trim < 0 || (trim & 0x40)) break;
        clock_for(10);
    }
    if (trim < 0 || !(trim & 0x40)) sel_log("amp: the oscillator trim did not report done (0x%02x)", trim & 0xff);
    for (k = 0; k < COUNT(SETUP); k++)
        if (A.cancel || put(AMP, &SETUP[k]) < 0) return -1;
    if (get1(HP, 0x00) < 0) {
        sel_log("amp: no headphone chip answers; the speakers play all the same");
    } else {
        for (k = 0; k < COUNT(HEADPHONES); k++)
            if (put(HP, &HEADPHONES[k]) < 0) break;
    }
    return 0;
}

static void *starter(void *arg)
{
    long long t0 = sel_now_ms();
    (void)arg;
    pthread_mutex_lock(&A.lock);
    if (bring_up() == 0) {
        A.up = 1;
        sel_log("amp: the speaker amplifier is set up, muted, in %lld ms", sel_now_ms() - t0);
    } else {
        power_down();
        sel_log("amp: not started: the menu is silent");
    }
    pthread_mutex_unlock(&A.lock);
    return NULL;
}

void s3amp_volume(int pct)
{
    int v;
    if (pct > 100) pct = 100;
    v = (pct * 63 + 50) / 100;
    /* the game's own sum: ~(int)((dB + 103.5) * 2), dB = 0.8125 v - 50 */
    A.vol = pct <= 0 ? MUTED : (uint8_t)~(107 + v * 13 / 8);
    if (pct <= 0) sel_log("amp: volume 0: silent");
    else sel_log("amp: volume %d of 100 is the game's %d of 63 (register 0x%02x)", pct, v, A.vol);
}

void s3amp_start(void)
{
    static int hooked;
    int rc;
    if (A.running) return;
    if (!hooked) { hooked = 1; atexit(s3amp_stop); }     /* an error's way out powers it down too */
    A.cancel = A.joined = 0;
    rc = pthread_create(&A.th, NULL, starter, NULL);
    if (rc) { sel_log("amp: no thread (%s): the menu is silent", strerror(rc)); return; }
    A.running = 1;
}

int s3amp_ready(void)
{
    if (!A.running) return -1;
    if (!A.joined) { pthread_join(A.th, NULL); A.joined = 1; }
    return A.up ? 0 : -1;
}

void s3amp_unmute(void)
{
    pthread_mutex_lock(&A.lock);
    if (A.up && !A.heard) {
        A.heard = 1;                  /* once: a bus that fails here is not tried again and again */
        if (channels(A.vol) == 0) {
            /* what a silent machine's log has to say: the pins (0x6c is the game's own state in
             * play), the chip's error register (0 = none) and the registers that mute it */
            unsigned char pins = s3_chain_now();
            sel_log("amp: playing%s (chain 0x%02x, error register 0x%02x, system 0x%02x, master 0x%02x, channel 0x%02x)",
                    pins & S3_PIN_NODES ? "" : " with the node boards' power off", pins, get1(AMP, 0x02) & 0xff,
                    get1(AMP, 0x05) & 0xff, get1(AMP, 0x07) & 0xff, get1(AMP, 0x08) & 0xff);
        }
    }
    pthread_mutex_unlock(&A.lock);
}

void s3amp_mute(void)
{
    pthread_mutex_lock(&A.lock);
    if (A.up && A.heard) channels(MUTED);
    pthread_mutex_unlock(&A.lock);
}

void s3amp_stop(void)
{
    if (!A.running) return;
    A.cancel = 1;
    s3amp_ready();
    A.running = 0;
    pthread_mutex_lock(&A.lock);
    if (A.up) {
        put1(AMP, 0x05, 0x40);
        clock_for(10);
        power_down();
        sel_log("amp: off");
    }
    pthread_mutex_unlock(&A.lock);
}
