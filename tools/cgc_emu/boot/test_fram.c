/* test_fram.c - pad_boot_fram.h against a model of the settings chip (tests/test_pad_boot_fram.py builds and runs it).
 * The power is cut after every byte written to the chip and before every fsync; after each cut the next power-up must
 * find a whole chip that belongs to its owner, and nobody's kept settings lost. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
static int cut = -1, points;
static void point(void) { if (cut >= 0 && points++ == cut) _exit(9); }
static int cut_fsync(int fd) { point(); return fsync(fd); }
#define fsync cut_fsync
#include "pad_boot_fram.h"

static uint8_t *chip_mem;
static int stuck = -1, noisy, writes;
static void rd(uint8_t *b, int n) { static int k; memcpy(b, chip_mem, (size_t)n); if (noisy) b[7] ^= (uint8_t)++k; }
static void wr(int at, const uint8_t *p, int n)
{
    int i;
    for (i = 0; i < n; i++) { point(); writes++; if (at + i != stuck) chip_mem[at + i] = p[i]; }
}
static void lg(const char *a, const char *b) { (void)a; (void)b; }
static const pf_chip c = {rd, wr, lg};
static char dir[200];
static uint8_t A[PF_SIZE], B[PF_SIZE], got[PF_SIZE + 1];

static void die(const char *s, int n) { printf("FAIL %s (%d)\n", s, n); exit(1); }
#define OK(x) do { if (!(x)) die(#x, cut); } while (0)
static void put(const char *n, const char *t, const void *b, int len) { int k = cut; cut = -1; pf_put(dir, n, t, b, len); cut = k; }
static int holds(const char *v, const uint8_t *want)
{
    char p[PF_PATH];
    pf_path(p, dir, v, ".fram");
    return pf_get(p, got, PF_SIZE + 1) == PF_SIZE && !memcmp(got, want, PF_SIZE);
}
static void wipe(void) { char s[256]; snprintf(s, sizeof s, "rm -rf '%s'", dir); if (system(s)) exit(2); mkdir(dir, 0755); }

int main(int argc, char **argv)
{
    char w[64];
    int i, n, st, done;
    if (argc < 2) return 2;
    snprintf(dir, sizeof dir, "%s/nv", argv[1]);
    chip_mem = mmap(NULL, PF_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    for (i = 0; i < PF_SIZE; i++) { A[i] = (uint8_t)(i * 7 + 3); B[i] = i % 700 ? A[i] : (uint8_t)~A[i]; }

    /* first change-over: a copy of the first version's settings; then each has its own */
    wipe(); memcpy(chip_mem, A, PF_SIZE);
    OK(pf_swap(&c, dir, "stock", "stock") && !pf_word(dir, "owner", w, sizeof w));
    OK(pf_swap(&c, dir, "stock", "two") && !writes && holds("stock", A) && holds("two", A));
    memcpy(chip_mem, B, PF_SIZE);
    OK(pf_swap(&c, dir, "stock", "stock") && holds("two", B) && !memcmp(chip_mem, A, PF_SIZE));
    OK(pf_swap(&c, dir, "stock", "two") && !memcmp(chip_mem, B, PF_SIZE));
    OK(pf_swap(&c, dir, "stock", "three") && !memcmp(chip_mem, A, PF_SIZE) && holds("two", B));

    /* a cut at every point */
    for (n = 0, done = 0; !done; n++) {
        wipe(); memcpy(chip_mem, A, PF_SIZE); put("two", ".fram", B, PF_SIZE);
        if (!fork()) { cut = n; pf_swap(&c, dir, "stock", "two"); _exit(0); }
        wait(&st);
        done = WEXITSTATUS(st) == 0;
        cut = -1;
        if (!pf_finish(&c, dir, "stock")) die("not finished after a cut", n);
        if (!pf_word(dir, "owner", w, sizeof w)) strcpy(w, "stock");
        if (memcmp(chip_mem, strcmp(w, "two") ? A : B, PF_SIZE)) die("chip is not its owner's", n);
        if (!holds("two", B)) die("two's settings lost", n);
        if (!strcmp(w, "two") && !holds("stock", A)) die("stock's settings lost", n);
        if (pf_word(dir, "journal", w, sizeof w)) die("journal left", n);
    }
    printf("cuts %d\n", n);

    /* a chip that does not take a byte: back to the owner, which is what is there */
    wipe(); memcpy(chip_mem, A, PF_SIZE); put("two", ".fram", B, PF_SIZE); stuck = 700;
    OK(!pf_swap(&c, dir, "stock", "two") && !memcmp(chip_mem, A, PF_SIZE) && !pf_word(dir, "journal", w, sizeof w));
    /* one that reads differently twice is left alone */
    stuck = -1; noisy = 1; writes = 0;
    OK(!pf_swap(&c, dir, "stock", "two") && !writes);
    /* one that does not answer is not kept over settings that are */
    noisy = 0; wipe(); put("stock", ".fram", A, PF_SIZE); put("two", ".fram", B, PF_SIZE); memset(chip_mem, 255, PF_SIZE);
    OK(pf_swap(&c, dir, "stock", "two") && holds("stock", A));
    puts("ok");
    return 0;
}
