/* pad_buttons.h - PAD-2373: remote buttons, the part the C runtimes have in common (Jersey Jack, Pinball Brothers).
 *
 * The app, over the machine's own remote access, writes one line into a file the machine keeps in memory:
 *     <deadline, uptime in 1/100 s> [sure] <button> ...
 * and until that deadline the runtime shows the game those buttons as pressed.  A line that is late, or that asks for
 * more than PADB_MAX_CS, presses nothing, so a dropped connection can never hold a button.  Nothing is pressed with
 * the coin door shut; a title whose door switch is not known needs the word "sure", which the app writes only after
 * the person has said somebody is at the machine.  The state goes back about once a second:
 *     pad1 <uptime in 1/100 s> <door: open|shut|none> <button> ...
 * The same two files and words are read by PadModes.cs, pad_modes.gd, padmodes_proc.py and padvm_proc.py;
 * core/remote_buttons.py writes them.  All of it is off unless the title folder's buttons.cfg says
 * "remote_buttons = on". */
#ifndef PAD_BUTTONS_H
#define PAD_BUTTONS_H
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PADB_CTL   "/dev/shm/pad-buttons"
#define PADB_STATE "/dev/shm/pad-buttons.state"
#define PADB_MAX_CS 300
enum { PADB_BACK, PADB_MINUS, PADB_PLUS, PADB_ENTER, PADB_START, PADB_LEFT, PADB_RIGHT, PADB_N };
enum { PADB_DOOR_NONE = -1, PADB_DOOR_SHUT = 0, PADB_DOOR_OPEN = 1 };
static const char *const padb_name[PADB_N] = { "back", "minus", "plus", "enter", "start", "left", "right" };

static long long padb_now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_BOOTTIME, &t)) return 0;
    return (long long)t.tv_sec * 100 + t.tv_nsec / 10000000;
}

static int padb_slurp(const char *path, char *b, size_t cap)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 0;
    ssize_t n = read(fd, b, cap - 1);
    close(fd);
    b[n > 0 ? n : 0] = 0;
    return n > 0;
}

/* no strtoll or sscanf: newer headers turn them into calls an older machine's C library lacks */
static long long padb_num(const char *s)
{
    long long v = 0;
    if (!*s) return 0;
    for (; *s; s++) { if (*s < '0' || *s > '9' || v > 1000000000000LL) return 0; v = v * 10 + (*s - '0'); }
    return v;
}

/* whether <dir>/buttons.cfg turns the option on */
static int padb_on(const char *dir)
{
    char p[600], b[512], *save = NULL;
    if (snprintf(p, sizeof p, "%s/buttons.cfg", dir) >= (int)sizeof p || !padb_slurp(p, b, sizeof b)) return 0;
    for (char *l = strtok_r(b, "\r\n", &save); l; l = strtok_r(NULL, "\r\n", &save)) {
        char *in = NULL, *k = strtok_r(l, " \t=", &in), *v = strtok_r(NULL, " \t=", &in);
        if (k && v && !strcmp(k, "remote_buttons")) return !strcmp(v, "on");
    }
    return 0;
}

/* the buttons to show as pressed now, as bits 1 << PADB_x */
static unsigned padb_want(int door)
{
    char b[160], *save = NULL;
    if (door == PADB_DOOR_SHUT || !padb_slurp(PADB_CTL, b, sizeof b)) return 0;
    char *w = strtok_r(b, " \r\n", &save);
    if (!w) return 0;
    long long until = padb_num(w), now = padb_now();
    if (now >= until || until - now > PADB_MAX_CS) return 0;
    unsigned m = 0; int sure = 0;
    while ((w = strtok_r(NULL, " \r\n", &save))) {
        if (!strcmp(w, "sure")) sure = 1;
        for (int i = 0; i < PADB_N; i++) if (!strcmp(w, padb_name[i])) m |= 1u << i;
    }
    return door == PADB_DOOR_NONE && !sure ? 0 : m;
}

/* say what this title has; at most once a second, sooner when the door moved */
static void padb_say(int door, unsigned have)
{
    static long long at; static int was = 9;
    long long now = padb_now();
    if (door == was && now - at < 100) return;
    char b[160];
    int n = snprintf(b, sizeof b, "pad1 %lld %s", now, door == PADB_DOOR_OPEN ? "open" : door == PADB_DOOR_SHUT ? "shut" : "none");
    for (int i = 0; i < PADB_N; i++) if (have & (1u << i)) n += snprintf(b + n, sizeof b - (size_t)n, " %s", padb_name[i]);
    n += snprintf(b + n, sizeof b - (size_t)n, "\n");
    int fd = open(PADB_STATE, O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0644);
    if (fd < 0) return;
    /* one write of the whole line, then the old tail off: a reader never finds the file empty */
    if (write(fd, b, (size_t)n) == n && ftruncate(fd, n) == 0) { at = now; was = door; }
    close(fd);
}
#endif
