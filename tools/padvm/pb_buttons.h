/* pb_buttons.h - PAD-2373: remote buttons in a Pinball Brothers game on its own I/O boards (Alien, Queen, ABBA).
 *
 * Works with or without modes: it needs no place in the game program.  A press is a switch frame (0x54 0x31 <sw> <1|0>)
 * put into what the game reads from its board, between two frames of the board's own.  Which switch is which comes from
 * the title folder's buttons.cfg: "enter = 72", and "door = 86 0" (the door switch and its value with the door open).
 * The door is read as the game reads it: its own answer when the game asks for every switch at start (0x53), then the
 * changes the board reports.  Until it is known the door counts as shut. */
#include "../jjp_emu/pad_buttons.h"
#include <poll.h>

static struct {
    int on, sw[PADB_N], door_sw, door_open, door, asked, fd, n;
    unsigned have, down;
    double next;
    uint8_t out[PADB_N * 4];
} BT = { .fd = -1 };

static void btn_init(const char *dir)
{
    char p[700], b[600], *save = NULL;
    if (!dir || !*dir || !padb_on(dir)) return;
    BT.door_sw = BT.asked = -1; BT.door = PADB_DOOR_NONE;
    snprintf(p, sizeof p, "%s/buttons.cfg", dir);
    if (!padb_slurp(p, b, sizeof b)) return;
    for (char *l = strtok_r(b, "\r\n", &save); l; l = strtok_r(NULL, "\r\n", &save)) {
        char *in = NULL, *k = strtok_r(l, " \t=", &in), *v = strtok_r(NULL, " \t=", &in), *w = strtok_r(NULL, " \t=", &in);
        if (!k || !v || *v < '0' || *v > '9') continue;
        int sw = (int)padb_num(v);
        if (sw > 255) continue;
        if (!strcmp(k, "door") && w) { BT.door_sw = sw; BT.door_open = *w == '1'; BT.door = PADB_DOOR_SHUT; }
        for (int i = 0; i < PADB_N; i++) if (!strcmp(k, padb_name[i])) { BT.sw[i] = sw; BT.have |= 1u << i; }
    }
    BT.on = BT.have != 0;
    say("remote buttons: on, %d buttons, %s", __builtin_popcount(BT.have),
        BT.door_sw >= 0 ? "only while the coin door is open" : "no door switch");
}

static void btn_door(int sw, int on)
{
    if (sw == BT.door_sw) BT.door = (on != 0) == BT.door_open ? PADB_DOOR_OPEN : PADB_DOOR_SHUT;
}

/* what the game writes: the switch it asks for */
static void btn_asks(const uint8_t *b, size_t n)
{
    if (n >= 3 && b[0] == 0xA3 && b[1] == 0x53) BT.asked = b[2];
}

/* a whole frame from the board */
static void btn_frame(int fd, const uint8_t *f, int n)
{
    if (!BT.on) return;
    BT.fd = fd;
    if (n == 4 && f[0] == 0x54 && f[1] == 0x31) btn_door(f[2], f[3]);
    else if (n == 3 && f[0] == 0x53 && BT.asked >= 0) { btn_door(BT.asked, f[2]); BT.asked = -1; }
}

/* before the game reads fd, which is between two frames: our bytes, or 0 */
static size_t btn_read(int fd, uint8_t *buf, size_t n, double now)
{
    if (!BT.on || fd != BT.fd || !n) return 0;
    if (!BT.n && now >= BT.next) {
        BT.next = now + 0.01;
        unsigned want = padb_want(BT.door) & BT.have;
        padb_say(BT.door, BT.have);
        for (int i = 0; i < PADB_N; i++) if ((want ^ BT.down) & (1u << i)) {
            int on = (want >> i) & 1;
            uint8_t f[4] = { 0x54, 0x31, (uint8_t)BT.sw[i], (uint8_t)on };
            memcpy(BT.out + BT.n, f, 4); BT.n += 4;
            if (on) say("remote buttons: %s pressed", padb_name[i]);
        }
        BT.down = want;
    }
    size_t k = (size_t)BT.n < n ? (size_t)BT.n : n;
    if (k) { memcpy(buf, BT.out, k); BT.n -= (int)k; memmove(BT.out, BT.out + k, (size_t)BT.n); }
    return k;
}

/* The game has a thread asleep in a blocking read, and a quiet board wakes it only two or three times a second, so a
 * short press would fall between two reads.  Wait here instead, looking for a press every 10 ms, until one of ours is
 * due (the bytes put in buf) or the board has something (0: the game's own read then returns at once). */
static size_t btn_wait(int fd, uint8_t *buf, size_t n, double (*now)(void))
{
    if (!BT.on || fd != BT.fd) return 0;
    int block = !(fcntl(fd, F_GETFL) & O_NONBLOCK);
    for (;;) {
        size_t k = btn_read(fd, buf, n, now());
        if (k || !block) return k;
        struct pollfd p = { .fd = fd, .events = POLLIN };
        if (poll(&p, 1, 10) != 0) return 0;
    }
}
