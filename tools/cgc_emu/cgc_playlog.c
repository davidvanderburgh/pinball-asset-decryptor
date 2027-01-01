/* cgc_playlog.c - what a Chicago Gaming machine plays, for the app's Sound and video log (PAD-2754).
 *
 * LD_PRELOADed into the rig's copy of the game, only when the log is asked for. Two kinds of program:
 *
 *   Attack from Mars, Pulp Fiction   play through SDL_mixer: ../ap_emu/padplaylog.c, taken in whole below
 *   Medieval Madness, Monster Bash,  mix by themselves, the way the DCS sound board did. Every sound, song and piece of
 *   Cactus Canyon                    speech starts in one routine of theirs, dcs_subc01_0181 ("start a sample"), found by
 *                                    its name. It looks the sample up in a table of 88-byte records, whose second field
 *                                    is the recording's file name, and leaves the record with the channel: read there.
 *
 * The routine's first instructions are checked one by one before anything is changed; a program where they differ is
 * left alone, and the list says so.
 *
 *   build.sh makes cgc_playlog.so, against the machine's own C library
 */
#define _GNU_SOURCE
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
/* the machine's C library (2.13) has this one in a library of its own, which the game may not have loaded */
static int pad_clock(clockid_t id, struct timespec *t) { return (int)syscall(SYS_clock_gettime, id, t); }
#define clock_gettime pad_clock
#define PAD_REOPEN
#include "../ap_emu/padplaylog.c"
#include <elf.h>
#include <stdint.h>
#include <sys/mman.h>

#define CUR 0x500                       /* in the board's state: the channel whose program is being run */
#define CHANNELS 0xf4                   /* and the channels themselves */
#define STRIDE 160
#define PROGRAM 8                       /* in a channel: where its program goes on */
#define SAMPLE 16
#define RECORD 28

static uint32_t state;
static void (*start_real)(void);

static void start_sample(void) {
    uint32_t cur = *(uint32_t *)(uintptr_t)(state + CUR);
    const uint8_t *prog = *(const uint8_t **)(uintptr_t)(state + CHANNELS + cur * STRIDE + PROGRAM);
    int ch = prog[0], loops = prog[4];
    const char *name;
    char b[72];
    int i;
    start_real();
    if (ch > 15) return;
    name = *(const char **)(uintptr_t)(state + CHANNELS + (uint32_t)ch * STRIDE + RECORD);
    if (!name) return;
    for (i = 0, name += 4; i < 64 && name[i] > 32 && name[i] < 127; i++) b[i] = name[i];
    b[i] = 0;
    note_at(!strncmp(b, "mu_", 3) || loops != 1 ? "music" : "sound", i ? b : NULL, loops != 1, ch, "id",
            *(int32_t *)(uintptr_t)(state + CHANNELS + (uint32_t)ch * STRIDE + SAMPLE));
}

static uint32_t symbol(const char *want) {
    int fd = open("/proc/self/exe", O_RDONLY | O_CLOEXEC);
    long size = fd < 0 ? -1 : lseek(fd, 0, SEEK_END);
    const uint8_t *e;
    uint32_t r = 0;
    if (size < (long)sizeof(Elf32_Ehdr)) { if (fd >= 0) close(fd); return 0; }
    e = mmap(NULL, (size_t)size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (e == MAP_FAILED) return 0;
    const Elf32_Ehdr *h = (const void *)e;
    if (!memcmp(e, ELFMAG, SELFMAG) && h->e_shoff && h->e_shoff + h->e_shnum * sizeof(Elf32_Shdr) <= (size_t)size) {
        const Elf32_Shdr *sh = (const void *)(e + h->e_shoff);
        for (int i = 0; i < h->e_shnum && !r; i++) {
            if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= h->e_shnum) continue;
            const Elf32_Sym *s = (const void *)(e + sh[i].sh_offset);
            const char *str = (const char *)(e + sh[sh[i].sh_link].sh_offset);
            for (unsigned k = 0; k < sh[i].sh_size / sizeof *s && !r; k++)
                if (s[k].st_value && !strcmp(str + s[k].st_name, want)) r = s[k].st_value;
        }
    }
    munmap((void *)e, (size_t)size);
    return r;
}

/* push.w {..., lr};  ldr rS, [pc, #n];  ldr.w rX, [rS, #0x500]: moved to a page of ours, and a jump put over them */
static int listen(uint32_t fn) {
    uint16_t *src = (uint16_t *)(uintptr_t)(fn & ~1u), *t;
    uint32_t lit, to = (uint32_t)(uintptr_t)start_sample | 1, on = (fn & ~1u) + 10;
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t base = (fn & ~1u) & ~(uintptr_t)(pg - 1);
    int n = 0, rs = src[2] >> 8 & 7, left = PROT_READ | PROT_EXEC;
    if (!(fn & 1) || src[0] != 0xe92d || !(src[1] & 0x4000) || (src[2] & 0xf800) != 0x4800
        || src[3] != (0xf8d0 | rs) || (src[4] & 0xfff) != CUR) return 0;
    lit = (((uint32_t)(uintptr_t)(src + 2) + 4) & ~3u) + (src[2] & 0xffu) * 4;
    state = *(uint32_t *)(uintptr_t)lit;
    t = mmap(NULL, (size_t)pg, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (t == MAP_FAILED) return 0;
    t[n++] = src[0]; t[n++] = src[1];
    for (int i = 0; i < 2; i++) {                           /* movw, movt rS: the address the literal held */
        uint32_t v = state >> (i * 16) & 0xffff;
        t[n++] = (uint16_t)((i ? 0xf2c0 : 0xf240) | v >> 12 | (v >> 11 & 1) << 10);
        t[n++] = (uint16_t)((v >> 8 & 7) << 12 | (uint32_t)rs << 8 | (v & 0xff));
    }
    t[n++] = src[3]; t[n++] = src[4];
    t[n++] = 0xf8df; t[n++] = 0xf000;                       /* ldr.w pc, [pc] */
    on |= 1;
    memcpy(t + n, &on, 4);
    __builtin___clear_cache((char *)t, (char *)(t + n + 2));
    start_real = (void (*)(void))(uintptr_t)((uint32_t)(uintptr_t)t | 1);
    if (mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    if ((fn & ~1u) & 2) *src++ = 0xbf00;
    src[0] = 0xf8df; src[1] = 0xf000;
    memcpy(src + 2, &to, 4);
    mprotect((void *)base, (size_t)pg * 2, left);
    __builtin___clear_cache((char *)src, (char *)(src + 4));
    return 1;
}

__attribute__((constructor)) static void begin_cgc(void) {
    uint32_t fn;
    if (out_fd < 0 || !(fn = symbol("dcs_subc01_0181"))) return;
    if (!listen(fn)) {
        char b[160];
        int fd = open(out_path, O_WRONLY | O_APPEND | O_CLOEXEC);
        int n = snprintf(b, sizeof b, "{\"s\": %ld, \"log\": \"off\", \"why\": \"This version of the game starts its "
                         "sounds in a way the log does not know.\"}\n", (long)time(NULL));
        if (fd >= 0 && write(fd, b, (size_t)n) < 0) n = 0;
        if (fd >= 0) close(fd);
    }
}
