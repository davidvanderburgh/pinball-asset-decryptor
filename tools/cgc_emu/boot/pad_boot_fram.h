/* pad_boot_fram.h - each version's own settings on a Chicago Gaming multi-boot card (PAD-2514).
 *
 * The remakes keep settings, audits and high scores in one FRAM chip on the board, so the chip's contents are changed
 * over when another version is started:
 *
 *   nv/<version>.fram   the chip as that version left it
 *   nv/owner            the version the chip belongs to now (none: the first one)
 *   nv/journal          a change-over is under way: the version whose contents are being written
 *
 * The order makes a power cut harmless: the old contents are on the disk before the chip is touched, the journal is on
 * the disk before the first byte, and the owner is written last. A journal found at power-up is a change-over cut
 * short: it is carried through before anything else, and the half-written chip is never saved over anybody's file.
 *
 * Plain C with two functions for the chip, so tests/test_pad_boot_fram.py runs it against a model of one.
 */
#ifndef PAD_BOOT_FRAM_H
#define PAD_BOOT_FRAM_H
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define PF_SIZE 0x8000               /* the whole of a 32 KB chip; a smaller one answers its own bytes again above its end */
#define PF_TRIES 3
#define PF_PATH 300

typedef struct {
    void (*rd)(uint8_t *buf, int n);                        /* from address 0 */
    void (*wr)(int at, const uint8_t *p, int n);
    void (*log)(const char *what, const char *which);
} pf_chip;

static int pf_path(char *out, const char *dir, const char *name, const char *tail)
{
    return snprintf(out, PF_PATH, "%s/%s%s", dir, name, tail) < PF_PATH;
}

static int pf_get(const char *path, void *buf, int cap)     /* bytes read, -1 when there is no such file */
{
    int fd = open(path, O_RDONLY), n = 0, r;
    if (fd < 0) return -1;
    while (n < cap && (r = (int)read(fd, (char *)buf + n, (size_t)(cap - n))) > 0) n += r;
    close(fd);
    return n;
}

static void pf_sync_dir(const char *dir)
{
    int fd = open(dir, O_RDONLY);
    if (fd >= 0) { fsync(fd); close(fd); }
}

/* a file replaced in one move, on the disk when this returns 1 */
static int pf_put(const char *dir, const char *name, const char *tail, const void *buf, int n)
{
    char path[PF_PATH], tmp[PF_PATH];
    int fd, ok = 1, at = 0, r;
    if (!pf_path(path, dir, name, tail) || !pf_path(tmp, dir, "new", ".tmp")) return 0;
    fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return 0;
    while (ok && at < n) {
        r = (int)write(fd, (const char *)buf + at, (size_t)(n - at));
        if (r <= 0) ok = 0; else at += r;
    }
    if (fsync(fd)) ok = 0;
    if (close(fd)) ok = 0;
    if (!ok || rename(tmp, path)) { unlink(tmp); return 0; }
    pf_sync_dir(dir);
    return 1;
}

static int pf_word(const char *dir, const char *name, char *out, int cap)       /* a one-word file; 1 when it has one */
{
    char path[PF_PATH];
    int n = pf_path(path, dir, name, "") ? pf_get(path, out, cap - 1) : -1;
    out[n > 0 ? n : 0] = 0;
    out[strcspn(out, "\r\n ")] = 0;
    return out[0] != 0;
}

static void pf_drop_journal(const char *dir)
{
    char path[PF_PATH];
    if (pf_path(path, dir, "journal", "")) unlink(path);
    pf_sync_dir(dir);
}

static int pf_flat(const uint8_t *b)                        /* one byte over and over: a blank chip, or none answering */
{
    int i;
    for (i = 1; i < PF_SIZE; i++) if (b[i] != b[0]) return 0;
    return 1;
}

/* the version's kept contents into the chip, only the bytes that differ, read back; 1 when the chip holds them */
static int pf_load(const pf_chip *c, const char *dir, const char *v)
{
    static uint8_t want[PF_SIZE + 1], have[PF_SIZE];
    char path[PF_PATH];
    int t, a, b;
    if (!pf_path(path, dir, v, ".fram") || pf_get(path, want, PF_SIZE + 1) != PF_SIZE) return 0;
    for (t = 0; t <= PF_TRIES; t++) {
        c->rd(have, PF_SIZE);
        if (!memcmp(have, want, PF_SIZE)) return 1;
        if (t == PF_TRIES) break;
        for (a = 0; a < PF_SIZE; a = b) {
            while (a < PF_SIZE && have[a] == want[a]) a++;
            for (b = a; b < PF_SIZE && have[b] != want[b]; b++) ;
            if (b > a) c->wr(a, want + a, b - a);
        }
    }
    return 0;
}

/* a change-over cut short is carried through (or, failing that, taken back). 1: the chip is whole again */
static int pf_finish(const pf_chip *c, const char *dir, const char *first)
{
    char v[64], owner[64];
    if (!pf_word(dir, "journal", v, sizeof v)) return 1;
    if (!pf_word(dir, "owner", owner, sizeof owner)) snprintf(owner, sizeof owner, "%s", first);
    c->log("carrying on the change of settings to", v);
    if (pf_load(c, dir, v)) {
        if (!pf_put(dir, "owner", "", v, (int)strlen(v))) return 0;
    } else if (!pf_load(c, dir, owner)) { c->log("the settings chip does not take the settings of", owner); return 0; }
    pf_drop_journal(dir);
    return 1;
}

/* the chip handed from its owner to `v`. 1: it is v's now; 0: nothing changed, its owner is the one to start */
static int pf_swap(const pf_chip *c, const char *dir, const char *first, const char *v)
{
    static uint8_t one[PF_SIZE], two[PF_SIZE];
    char owner[64], path[PF_PATH], src[PF_PATH];
    mkdir(dir, 0755);
    if (!pf_finish(c, dir, first)) return 0;
    if (!pf_word(dir, "owner", owner, sizeof owner)) snprintf(owner, sizeof owner, "%s", first);
    if (!strcmp(owner, v)) return 1;
    c->rd(one, PF_SIZE);
    c->rd(two, PF_SIZE);
    if (memcmp(one, two, PF_SIZE)) { c->log("the settings chip reads differently twice; staying with", owner); return 0; }
    if (!pf_path(path, dir, owner, ".fram")) return 0;
    if (!(pf_flat(one) && access(path, F_OK) == 0) && !pf_put(dir, owner, ".fram", one, PF_SIZE)) {
        c->log("could not keep the settings of", owner);
        return 0;
    }
    if (!pf_path(path, dir, v, ".fram") || !pf_path(src, dir, first, ".fram")) return 0;
    if (pf_get(path, two, PF_SIZE) != PF_SIZE) {            /* its first start: as the first version has them */
        if (pf_get(src, two, PF_SIZE) != PF_SIZE) memcpy(two, one, PF_SIZE);
        if (!pf_put(dir, v, ".fram", two, PF_SIZE)) return 0;
    }
    if (!pf_put(dir, "journal", "", v, (int)strlen(v))) return 0;
    if (pf_load(c, dir, v) && pf_put(dir, "owner", "", v, (int)strlen(v))) {
        pf_drop_journal(dir);
        return 1;
    }
    c->log("the settings chip did not take the settings of", v);
    if (pf_load(c, dir, owner)) pf_drop_journal(dir);       /* else the journal stays: tried again at power-up */
    return 0;
}

#endif
