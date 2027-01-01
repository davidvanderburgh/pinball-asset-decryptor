/* stubs_s3.c - the Stern Spike 3 build of the selector (PAD-1263): its
 * buttons, and what it leaves out.
 *
 * BUTTONS: `--input hw` on Spike 3 is the CPU board's cabinet-input chain,
 * /dev/spidev4.0: SPI mode 3, 100 kHz, 8 bytes out / 8 bytes in, ACTIVE LOW
 * (0xff = nothing pressed). The game polls it ~3000 times a second and its
 * first transfers send eight zero bytes, which is what the menu sends. Byte 0
 * carries the coin door's service buttons, measured in Guided Setup
 * (docs/plans/spike3_emulation.md, stage 4c):
 *
 *   bit 0 SELECT     -> EV_SELECT  (boots the highlighted image)
 *   bit 1 NEXT       -> EV_PLUS    (moves the highlight on)
 *   bit 2 PREVIOUS   -> EV_MINUS   (moves it back)
 *   bit 3 BACK       -> EV_BACK
 *
 * The flippers, START and ACTION sit on the node boards behind the bridge:
 * input_s3bus.c reads them on its own thread (PAD-2796). The boards have power
 * with the coin door shut only, and the coin door's buttons are in reach with
 * it open only, so the menu needs both. PADSELECT_SPI overrides the device.
 *
 * THE COIN DOOR: byte 1 bit 7 is its interlock, 0 = shut (PAD-1142).
 *
 * PANEL (PAD-2790): byte 1 of the same reply, bits 4 and 5 (active low), says
 * which LCD the machine has: 0 1920x1080, 1 1360x768, 2 1024x600, 3 800x480.
 * The game and Stern's boot splash read it there (they keep the reply one byte
 * along, so their "input 20 and 21" are these two bits).
 *
 * POWER (PAD-2793): the last byte SENT switches the speaker amplifier's power
 * (s3amp.c) and the node boards' (input_s3bus.c); s3amp.h has the bits. Every
 * transfer sends them as they stand: a poll that sent zeros would switch both off.
 *
 * LEFT OUT: the Spike 2 codecs (codec.c) and the Spike 2 node bus and bridge
 * MCU (input_hw.c). Sound is audio_alsa.c, behind s3amp.c.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include "input.h"
#include "input_s3bus.h"
#include "codec.h"
#include "log.h"
#include "s3panel.h"
#include "s3amp.h"

/* linux/spi/spidev.h, by hand */
struct spi_xfer {
    uint64_t tx_buf, rx_buf;
    uint32_t len, speed_hz;
    uint16_t delay_usecs;
    uint8_t bits_per_word, cs_change, tx_nbits, rx_nbits, word_delay_usecs, pad;
};
#define SPI_IOC_MAGIC 'k'
#define SPI_IOC_MESSAGE_1    _IOW(SPI_IOC_MAGIC, 0, char[sizeof(struct spi_xfer)])
#define SPI_IOC_WR_MODE      _IOW(SPI_IOC_MAGIC, 1, uint8_t)
#define SPI_IOC_WR_MAX_SPEED _IOW(SPI_IOC_MAGIC, 4, uint32_t)

#define S3_SPI_DEFAULT "/dev/spidev4.0"

struct s3spi {
    struct input base;
    int fd;
    long long xfers, fails, changes;
    unsigned char last0;
    struct s3bus *bus;           /* flippers, START and ACTION, or NULL */
};

static const struct { int bit, ev; } S3_KEYS[] = {
    { 0, EV_SELECT }, { 1, EV_PLUS }, { 2, EV_MINUS }, { 3, EV_BACK },
};
#define NKEYS ((int)(sizeof S3_KEYS / sizeof *S3_KEYS))

unsigned char s3_chain_pins;

/* one look at the chain: seven zero bytes and the power pins out, its eight bytes in */
static int s3_xfer(int fd, unsigned char rx[8])
{
    unsigned char tx[8] = { 0, 0, 0, 0, 0, 0, 0, s3_chain_now() };
    struct spi_xfer x;
    memset(rx, 0xff, 8);
    memset(&x, 0, sizeof x);
    x.tx_buf = (uint64_t)(uintptr_t)tx;
    x.rx_buf = (uint64_t)(uintptr_t)rx;
    x.len = sizeof tx;
    return ioctl(fd, SPI_IOC_MESSAGE_1, &x);
}

/* the chain, set up as the game sets it up, or -1 */
static int s3_spi_open(const char *path)
{
    uint8_t mode = 3;
    uint32_t speed = 100000;
    int fd = open(path, O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    if (ioctl(fd, SPI_IOC_WR_MODE, &mode) < 0 || ioctl(fd, SPI_IOC_WR_MAX_SPEED, &speed) < 0)
        sel_log("input: %s: setting mode 3 / 100 kHz failed (%s), reading anyway", path, strerror(errno));
    return fd;
}

/* s3amp.c's own way onto the chain */
int s3_chain_open(void)
{
    const char *path = getenv("PADSELECT_SPI");
    return s3_spi_open(path && *path ? path : S3_SPI_DEFAULT);
}

int s3_chain_send(int fd)
{
    unsigned char rx[8];
    return s3_xfer(fd, rx);
}

int s3_panel_size(int *w, int *h)
{
    static const int size[4][2] = { { 1920, 1080 }, { 1360, 768 }, { 1024, 600 }, { 800, 480 } };
    const char *path = getenv("PADSELECT_SPI");
    unsigned char rx[8];
    int fd, k;
    if (!path || !*path) path = S3_SPI_DEFAULT;
    fd = s3_spi_open(path);
    if (fd < 0 || s3_xfer(fd, rx) < 0) {
        sel_log("panel: %s does not answer (%s): size unknown", path, strerror(errno));
        if (fd >= 0) close(fd);
        return -1;
    }
    close(fd);
    k = (~rx[1] >> 4) & 3;
    *w = size[k][0];
    *h = size[k][1];
    sel_log("panel: type %d, %dx%d (input byte 1 = 0x%02x)", k, *w, *h, rx[1]);
    return 0;
}

static void s3spi_poll(struct input *in, long long now_ms)
{
    struct s3spi *s = (struct s3spi *)in;
    unsigned char rx[8];
    int k;
    (void)now_ms;
    if (s->fd < 0) return;
    if (s3_xfer(s->fd, rx) < 0) {
        if (s->fails++ < 3) sel_log("input: spi transfer failed (%s)", strerror(errno));
        return;
    }
    s->xfers++;
    if (rx[0] != s->last0) { s->changes++; s->last0 = rx[0]; }
    s3bus_door(s->bus, rx[1] >> 7);
    for (k = 0; k < NKEYS; k++)
        input_sample(&s->base, KEY_OF(S3_KEYS[k].ev), !(rx[0] & (1u << S3_KEYS[k].bit)));
}

static void s3spi_close(struct input *in)
{
    struct s3spi *s = (struct s3spi *)in;
    s3bus_close(s->bus);
    /* the game starts from zeros and raises the node power itself: leave the chain as a power-up does */
    s3_chain_clear(S3_PIN_NODES);
    if (s->fd >= 0) s3_chain_send(s->fd);
    sel_log("input: spi %lld transfers, %lld failed, %lld changes of the service byte",
            s->xfers, s->fails, s->changes);
    if (s->fd >= 0) close(s->fd);
    pthread_mutex_destroy(&s->base.lock);
    free(s);
}

static const struct input_ops s3spi_ops = { s3spi_poll, s3spi_close };

struct input *input_hw_open(const struct input_cfg *cfg)
{
    struct s3spi *s = calloc(1, sizeof *s);
    const char *dev = getenv("PADSELECT_SPI");
    int k;
    if (!s) return NULL;
    /* the Spike 2 default (/dev/spidev1.0) means "the machine's": Spike 3's is spidev4.0 */
    if (!dev || !*dev)
        dev = (cfg && cfg->spi && *cfg->spi && strcmp(cfg->spi, "/dev/spidev1.0")) ? cfg->spi : S3_SPI_DEFAULT;
    input_base_init(&s->base, &s3spi_ops);
    for (k = 0; k < KEY_COUNT; k++) s->base.present[k] = 0;
    for (k = 0; k < NKEYS; k++) s->base.present[KEY_OF(S3_KEYS[k].ev)] = 1;
    s->last0 = 0xff;
    s->fd = strcmp(dev, "none") ? s3_spi_open(dev) : -1;
    if (s->fd < 0) {
        sel_log("input: cannot open %s (%s): no coin-door buttons",
                dev, strerror(errno));
    } else {
        sel_log("input: Spike 3 coin door on %s (SELECT boots, NEXT / PREVIOUS move)", dev);
    }
    /* the node boards' power, before the first word on their bus as in the game; and on with no bus
     * port too, since the game is never heard without it */
    s3_chain_set(S3_PIN_NODES);
    if (s->fd >= 0) {
        s3_chain_send(s->fd);
        sel_log("input: node board power on (chain 0x%02x)", s3_chain_now());
    }
    s->bus = s3bus_open(&s->base, cfg);
    return &s->base;
}

int input_hw_bridge(struct input *in, unsigned char cmd, unsigned char arg)
{
    (void)in; (void)cmd; (void)arg;
    return -1;
}

void input_hw_amp_mute(struct input *in, int mute) { (void)in; (void)mute; }

void codec_configure(const char *mode) { (void)mode; }
void codec_snapshot(const char *when) { (void)when; }
void codec_after_reset(void) { }
int  codec_power_up(void) { return 0; }
void codec_restore(void) { }
