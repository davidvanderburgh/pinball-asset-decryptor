/* s3dev.c - the CPU board's two buses, answered INSIDE the game (PAD-1090).
 *
 * LD_PRELOAD (aarch64), beside s3kms/s3alsa/s3vid. It replaces three host-side
 * pieces that only a specially built PC had - so the Spike 3 rig runs on a
 * stock WSL kernel and stock qemu-user, for anyone who brings their card's
 * own OTP key:
 *
 *   /dev/spidev4.0   the cabinet inputs (SPI chain). Was s3spid.c, a CUSE
 *                    device, plus qemu-spi-ioctls.patch. Same answer here:
 *                    every SPI_IOC_MESSAGE transfer's rx is the slot's live
 *                    spi.in (PAD_S3_SPI_IN, bound at /run/padspi), byte for
 *                    byte, 0xff past its end - ACTIVE LOW, 0xff = at rest.
 *   /dev/i2c-10      the amp/EEPROM bus. Was the kernel's i2c-stub (not in a
 *                    stock WSL kernel) with this ticket's I2C_RDWR addition,
 *                    plus qemu-i2c-ioctls.patch. The SAME generic register
 *                    store, moved here unchanged: per chip address a 256-byte
 *                    register file and a pointer; a write's first byte sets
 *                    the pointer and the rest are stored (auto-increment); a
 *                    read returns stored bytes (auto-increment); every
 *                    address ACKs. Nothing in it knows any chip - it is the
 *                    stub's model, and the game's own driver supplies every
 *                    value it later reads back (MAX9850 init verifies them).
 *
 * The game opens both devices by path; open() here hands out a /dev/null fd
 * and remembers what it stands for, so the paths need not exist in the
 * chroot and no ioctl ever reaches qemu or a kernel. Only the calls the game
 * makes are answered (measured: SPI_IOC_MESSAGE(1) and the SPI settings,
 * I2C_SLAVE, I2C_FUNCS, I2C_RDWR); anything else on these fds is ENOTTY.
 * PAD_S3_DEV=0 leaves both alone (the old CUSE/i2c-stub path).
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#define MAXFD 4096
enum { NONE, SPI, I2C };
static unsigned char kind[MAXFD];
static unsigned short i2c_addr[MAXFD];

static int on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_S3_DEV");
        v = !(e && e[0] == '0');
    }
    return v;
}

static int devkind(const char *path)
{
    if (!path || !on())
        return NONE;
    if (!strcmp(path, "/dev/spidev4.0"))
        return SPI;
    if (!strcmp(path, "/dev/i2c-10"))
        return I2C;
    return NONE;
}

static int stand_in(int k)
{
    int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    int fd = real_open("/dev/null", O_RDWR | O_CLOEXEC);
    if (fd >= 0 && fd < MAXFD) {
        kind[fd] = (unsigned char)k;
        i2c_addr[fd] = 0;
        fprintf(stderr, "[s3dev] %s answered in the game (fd %d)\n",
                k == SPI ? "/dev/spidev4.0" : "/dev/i2c-10", fd);
    }
    return fd;
}

int open(const char *path, int flags, ...)
{
    int k = devkind(path), mode = 0;
    static int (*real)(const char *, int, ...);
    if (k)
        return stand_in(k);
    if (flags & (O_CREAT | O_TMPFILE)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    if (!real)
        real = dlsym(RTLD_NEXT, "open");
    return real(path, flags, mode);
}
int open64(const char *path, int flags, ...) __attribute__((alias("open")));

int openat(int dirfd, const char *path, int flags, ...)
{
    int k = devkind(path), mode = 0;
    static int (*real)(int, const char *, int, ...);
    if (k)
        return stand_in(k);
    if (flags & (O_CREAT | O_TMPFILE)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    if (!real)
        real = dlsym(RTLD_NEXT, "openat");
    return real(dirfd, path, flags, mode);
}
int openat64(int dirfd, const char *path, int flags, ...) __attribute__((alias("openat")));

int close(int fd)
{
    static int (*real)(int);
    if (fd >= 0 && fd < MAXFD)
        kind[fd] = NONE;
    if (!real)
        real = dlsym(RTLD_NEXT, "close");
    return real(fd);
}

/* ---- the SPI chain ---------------------------------------------------- */
struct spi_xfer {                 /* struct spi_ioc_transfer, 32 bytes */
    uint64_t tx_buf, rx_buf;
    uint32_t len, speed_hz;
    uint16_t delay_usecs;
    uint8_t bits_per_word, cs_change, tx_nbits, rx_nbits, word_delay_usecs, pad;
};
static uint8_t spi_mode, spi_lsb, spi_bits = 8;
static uint32_t spi_speed = 1000000, spi_mode32;

static int spi_live(uint8_t *buf, int max)
{
    static int fd = -2;
    if (fd == -2) {
        const char *p = getenv("PAD_S3_SPI_IN");
        int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
        fd = (p && *p) ? real_open(p, O_RDONLY | O_CLOEXEC) : -1;
        if (fd < 0)
            fprintf(stderr, "[s3dev] no cabinet inputs (PAD_S3_SPI_IN=%s): idle\n",
                    p ? p : "");
    }
    if (fd < 0)
        return 0;
    {
        ssize_t n = pread(fd, buf, (size_t)max, 0);
        return n > 0 ? (int)n : 0;
    }
}

/* PACE THE SPI CHAIN AS THE WIRE DOES (PAD-1090; Spike 2 learned it first:
 * hwshim.c spi_pace_us). The game reads the cabinet inputs in a loop with no
 * sleep of its own; on the machine each transfer takes its bits / clock, and
 * the game COUNTS TRANSFERS to time a held button - a held cabinet switch
 * auto-repeats in its menus by that count (padsw.h: on Spike 2's Main Menu
 * 120 and 200 ms moved the cursor 0 rows, 300 ms 3). Answered instantly, the
 * loop ran far faster than the wire, a 130 ms keypress counted as a long
 * hold, and one press of a flipper ran the Main Menu's highlight for 2.5 s
 * (David's recording) - while burning a core. So each message takes the time
 * the wire would: sum of len * bits / speed_hz (+ delay_usecs).
 * PAD_S3_SPI_US=<n> forces n us a message; PAD_S3_SPI_US=0 free-runs. */
static void spi_pace(uint64_t ns)
{
    static long fixed = -2;
    struct timespec ts;
    if (fixed == -2) {
        const char *p = getenv("PAD_S3_SPI_US");
        fixed = (p && *p) ? atol(p) : -1;
    }
    if (fixed >= 0)
        ns = (uint64_t)fixed * 1000;
    {
        static int said;
        if (!said) {
            said = 1;
            fprintf(stderr, "[s3dev] SPI paced as the wire: %llu us a message%s\n",
                    (unsigned long long)(ns / 1000), fixed >= 0 ? " (PAD_S3_SPI_US)" : "");
        }
    }
    if (!ns)
        return;
    ts.tv_sec = (time_t)(ns / 1000000000ull);
    ts.tv_nsec = (long)(ns % 1000000000ull);
    nanosleep(&ts, NULL);
}

static void amp_chain(uint8_t pins);

/* PAD-2793: the last byte sent also carries the node boards' power, bit 0x40. s3bridge.py is the node
 * boards, in a process of its own, so what was sent goes into the slot's spi.out (PAD_S3_SPI_OUT): the
 * byte as it stands, and a count of the times the power was dropped (a drop it did not see the end of
 * still resets the boards). */
#define NODE_POWER 0x40
static void chain_out(uint8_t pins)
{
    static int fd = -2;
    static uint8_t was[2];
    uint8_t now[2];
    if (fd == -2) {
        const char *p = getenv("PAD_S3_SPI_OUT");
        int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
        fd = (p && *p) ? real_open(p, O_RDWR | O_CLOEXEC) : -1;
        if (fd >= 0 && pread(fd, was, 2, 0) != 2)
            was[0] = was[1] = 0;
    }
    if (fd < 0 || pins == was[0])
        return;
    now[0] = pins;
    now[1] = (uint8_t)(was[1] + ((was[0] & NODE_POWER) && !(pins & NODE_POWER)));
    if (pwrite(fd, now, 2, 0) == 2)
        memcpy(was, now, 2);
}

static int spi_ioctl(unsigned long cmd, void *arg)
{
    unsigned nr = (cmd >> 0) & 0xff, type = (cmd >> 8) & 0xff;
    unsigned size = (cmd >> 16) & 0x3fff, dir = (cmd >> 30) & 3;
    void *val = NULL;
    unsigned vsz = 0;
    if (type != 'k') {
        errno = ENOTTY;
        return -1;
    }
    if (nr == 0) {                                     /* SPI_IOC_MESSAGE(n) */
        struct spi_xfer *t = arg;
        unsigned n = size / sizeof(*t), i, j, total = 0;
        uint8_t live[64];
        int live_len = spi_live(live, sizeof(live));
        uint64_t ns = 0;
        for (i = 0; i < n; i++) {
            uint8_t *rx = (uint8_t *)(uintptr_t)t[i].rx_buf;
            const uint8_t *tx = (const uint8_t *)(uintptr_t)t[i].tx_buf;
            uint32_t hz = t[i].speed_hz ? t[i].speed_hz : spi_speed;
            unsigned bits = t[i].bits_per_word ? t[i].bits_per_word : (spi_bits ? spi_bits : 8);
            if (rx)
                for (j = 0; j < t[i].len; j++)
                    rx[j] = j < (unsigned)live_len ? live[j] : 0xff;
            total += t[i].len;
            if (tx && t[i].len == 8) {
                amp_chain(tx[7]);
                chain_out(tx[7]);
            }
            if (hz)
                ns += (uint64_t)t[i].len * bits * 1000000000ull / hz;
            ns += (uint64_t)t[i].delay_usecs * 1000;
        }
        spi_pace(ns);
        return (int)total;
    }
    switch (nr) {                                      /* the settings */
    case 1: val = &spi_mode; vsz = 1; break;
    case 2: val = &spi_lsb; vsz = 1; break;
    case 3: val = &spi_bits; vsz = 1; break;
    case 4: val = &spi_speed; vsz = 4; break;
    case 5: val = &spi_mode32; vsz = 4; break;
    default:
        errno = ENOTTY;
        return -1;
    }
    if (dir & 1)                                       /* _IOC_WRITE */
        memcpy(val, arg, vsz);
    else
        memcpy(arg, val, vsz);
    return 0;
}

/* ---- the amp bus: i2c-stub's generic register store, unchanged --------- */
struct chip { uint8_t reg[256]; uint8_t ptr; };
static struct chip *chips[128];
/* the addresses s3run.sh loaded i2c-stub with; any other address ACKs and
 * reads zero, as the stub's I2C_RDWR addition did */
static const uint8_t chip_addr[] = { 0x10, 0x48, 0x4c, 0x4d, 0x4e, 0x50, 0x51, 0x52, 0x53 };

static struct chip *chip_at(unsigned a)
{
    unsigned k;
    if (a >= 128)
        return NULL;
    for (k = 0; k < sizeof(chip_addr); k++)
        if (chip_addr[k] == a) {
            if (!chips[a])
                chips[a] = calloc(1, sizeof(struct chip));
            return chips[a];
        }
    return NULL;
}

/* ---- the speaker amp's volume (PAD-1560) -------------------------------
 * The game sets its volume on the speaker amplifier, a TAS5711-family part
 * at 0x1b, never in its PCM: master volume 0x07, channel volume 0x08/0x09
 * (0x0a the third channel), every step 0.5 dB, 0x30 = 0 dB, 0xff = mute
 * (walking_dead_remastered_le 0.92, measured: 0x64 after Guided Setup,
 * Service Plus lowers it, Minus raises it). Nothing here ever reached the
 * sound, so a run played at full level whatever the menu said (Mike: "they
 * go up and down but volume stays high"). As on Spike 2 (alsastub.c,
 * PAD-1302) the gain scales ONLY what goes to the speakers: s3alsa.so reads
 * pad_s3_amp_gain_q16 (65536 = the game's full level, never above it).
 * PAD_GAME_VOLUME=0 plays full level as before.
 *
 * PAD-2793: AND ITS POWER. The amp is held in reset by the cabinet chain: bits
 * 0x08, 0x20 and 0x04 of the last of the eight bytes SENT are its reset and
 * power pins, all 0 at power-up. Out of reset its registers are the part's own
 * (0x05 = 0x40 = every channel shut down, master 0x07 = 0xff = mute), so until
 * a program raises the pins, clears 0x05's bit 6 and sets the volume, the
 * speakers get nothing - as on the machine. The games all do; the boot menu has
 * to as well, and here a menu that forgets is silent. Before, the speakers
 * played whatever was written. PAD_S3_AMP_STRICT=1 also refuses the amp's
 * address while it is in reset, as the part would (off by default: the game
 * raises the pins on another thread, which a loaded PC can hold up). */
#define AMP_ADDR 0x1b
#define AMP_PINS 0x2c
#define AMP_RESET 0x08
int pad_s3_amp_gain_q16 = 0;
static uint8_t amp_reg[256];
static int amp_seen;
static uint8_t amp_pins;
static void amp_level(void);

static void amp_defaults(void)
{
    amp_seen = 1;
    memset(amp_reg, 0, sizeof amp_reg);
    amp_reg[0x05] = 0x40;
    amp_reg[0x07] = 0xff;
    amp_reg[0x08] = amp_reg[0x09] = amp_reg[0x0a] = 0x30;
    amp_reg[0x1b] = 0x40;                  /* the oscillator trim: done */
}

static int i2c_trace(void)
{
    static int trace = -1;
    if (trace < 0)
        trace = getenv("PAD_S3_I2C_TRACE") && *getenv("PAD_S3_I2C_TRACE") == '1';
    return trace;
}

static void amp_chain(uint8_t pins)        /* the last byte sent on the cabinet chain */
{
    if (pins == amp_pins)
        return;
    if (i2c_trace())
        fprintf(stderr, "[s3dev] cabinet chain byte 7 = 0x%02x\n", pins);
    amp_pins = pins;
    if (!(pins & AMP_RESET) || !amp_seen)
        amp_defaults();
    amp_level();
}

static void amp_write(unsigned reg, uint8_t v)
{
    if (!amp_seen)
        amp_defaults();
    amp_reg[reg & 0xff] = v;
    if (reg == 0x05 || (reg >= 0x07 && reg <= 0x09))
        amp_level();
}

static void amp_level(void)
{
    static int on = -1, last_steps = -2, last_up = -1;
    int master, ch, steps, k, up;
    double g = 65536.0;
    up = (amp_pins & AMP_PINS) == AMP_PINS && !(amp_reg[0x05] & 0x40);
    if (up != last_up) {
        last_up = up;
        last_steps = -2;
        fprintf(stderr, "[s3dev] speaker amp %s\n", up ? "on" : "off");
    }
    if (on < 0) {
        const char *e = getenv("PAD_GAME_VOLUME");
        on = !(e && e[0] == '0' && !e[1]);
        if (!on)
            fprintf(stderr, "[s3dev] PAD_GAME_VOLUME=0: the game's volume is ignored, full level\n");
    }
    if (!up || !on) {
        pad_s3_amp_gain_q16 = up ? 65536 : 0;
        return;
    }
    master = amp_reg[0x07];
    ch = amp_reg[0x08] < amp_reg[0x09] ? amp_reg[0x08] : amp_reg[0x09];   /* the louder */
    steps = (master == 0xff || ch == 0xff) ? -1 : (master - 0x30) + (ch - 0x30);
    if (steps == last_steps)
        return;
    last_steps = steps;
    if (steps < 0 && (master == 0xff || ch == 0xff)) {
        pad_s3_amp_gain_q16 = 0;
        fprintf(stderr, "[s3dev] game volume: amp 0x%02x master 0x%02x speakers 0x%02x = mute\n",
                AMP_ADDR, master, ch);
        return;
    }
    for (k = 0; k < steps; k++)
        g *= 0.94406087628592;                 /* -0.5 dB */
    pad_s3_amp_gain_q16 = steps <= 0 ? 65536 : (int)(g + 0.5);
    fprintf(stderr, "[s3dev] game volume: amp 0x%02x master 0x%02x speakers 0x%02x = %s%d.%d dB\n",
            AMP_ADDR, master, ch, steps > 0 ? "-" : "", (steps > 0 ? steps : 0) / 2,
            (steps > 0 ? steps : 0) % 2 * 5);
}

struct i2c_msg_a64 { uint16_t addr, flags, len, pad; uint8_t *buf; };
struct i2c_rdwr_a64 { struct i2c_msg_a64 *msgs; uint32_t nmsgs; };

static uint8_t amp_ptr;

static int amp_strict(void)
{
    static int v = -1;
    if (v < 0)
        v = getenv("PAD_S3_AMP_STRICT") && *getenv("PAD_S3_AMP_STRICT") == '1';
    return v;
}

static int i2c_ioctl(int fd, unsigned long cmd, void *arg)
{
    switch (cmd) {
    case 0x0703:                                       /* I2C_SLAVE */
    case 0x0706:                                       /* I2C_SLAVE_FORCE */
        i2c_addr[fd] = (unsigned short)(uintptr_t)arg;
        return 0;
    case 0x0705:                                       /* I2C_FUNCS */
        *(unsigned long *)arg = 0x0eff0001UL;           /* I2C + SMBus */
        return 0;
    case 0x0701: case 0x0702: case 0x0704: case 0x0708:
        return 0;                                      /* retries, timeout... */
    case 0x0707: {                                     /* I2C_RDWR */
        struct i2c_rdwr_a64 *d = arg;
        unsigned i, j;
        if (!d || !d->msgs || d->nmsgs == 0 || d->nmsgs > 42) {
            errno = EINVAL;
            return -1;
        }
        for (i = 0; i < d->nmsgs; i++) {
            struct i2c_msg_a64 *m = &d->msgs[i];
            struct chip *c = chip_at(m->addr);
            if (m->addr == AMP_ADDR && !(amp_pins & AMP_RESET) && amp_strict()) {
                errno = ENXIO;                         /* in reset: nobody answers */
                return -1;
            }
            if (m->flags & 1) {                        /* I2C_M_RD */
                static uint8_t said_rd[128];
                if (!said_rd[m->addr & 127]) {         /* what the game reads, once each */
                    said_rd[m->addr & 127] = 1;
                    fprintf(stderr, "[s3dev] i2c 0x%02x: first read (%u bytes at 0x%02x)\n",
                            m->addr, m->len, c ? c->ptr : 0);
                }
                for (j = 0; j < m->len; j++)
                    m->buf[j] = m->addr == AMP_ADDR ? amp_reg[amp_ptr++] : c ? c->reg[c->ptr++] : 0;
            } else if (m->len > 0) {
                static int traced;
                if (i2c_trace() && traced < 20000) {         /* PAD-1560: what the game writes */
                    traced++;
                    fprintf(stderr, "[s3dev] i2c 0x%02x w 0x%02x:", m->addr, m->buf[0]);
                    for (j = 1; j < m->len && j < 21; j++)
                        fprintf(stderr, " %02x", m->buf[j]);
                    fprintf(stderr, "%s\n", m->len > 21 ? " ..." : "");
                }
                if (m->addr == AMP_ADDR)
                    amp_ptr = m->buf[0];
                /* auto-increment, as the part does - within its one-byte registers: 0x20 and up are
                 * 4 to 20 bytes wide and written whole, so their bytes are not other registers */
                if (m->addr == AMP_ADDR && m->buf[0] < 0x20)
                    for (j = 1; j < m->len; j++)
                        amp_write(m->buf[0] + j - 1, m->buf[j]);
                if (c) {
                    c->ptr = m->buf[0];
                    for (j = 1; j < m->len; j++)
                        c->reg[c->ptr++] = m->buf[j];
                }
            }
        }
        return (int)d->nmsgs;
    }
    }
    errno = ENOTTY;
    return -1;
}

int ioctl(int fd, unsigned long cmd, ...)
{
    static int (*real)(int, unsigned long, ...);
    va_list ap;
    void *arg;
    va_start(ap, cmd);
    arg = va_arg(ap, void *);
    va_end(ap);
    if (fd >= 0 && fd < MAXFD && kind[fd] == SPI)
        return spi_ioctl(cmd, arg);
    if (fd >= 0 && fd < MAXFD && kind[fd] == I2C)
        return i2c_ioctl(fd, cmd, arg);
    if (!real)
        real = dlsym(RTLD_NEXT, "ioctl");
    return real(fd, cmd, arg);
}
