/* padgdhealth.c - PAD-1796: the health counts and crash record on Looney Tunes (Godot), included by padgd.c.
 *
 * The Unity titles' runtime is preloaded and sits on libc's write and read (unity/padgate.c).  Looney Tunes' update
 * carries no launch line to preload from: our code comes in only as this GDExtension, which pad_modes.gd loads at
 * start.  So as it loads it points the game program's own imports of write, read and close (its GOT slots) at the
 * counters here, which read the Warden board's messages the way padgate.c does (padvm_health.h: ph_spk_out and
 * ph_spk_in).  The game's calls then reach libc as before, with one more step on the way.
 *
 * The files (pad_health.log every 60 s, pad_crash.log) go to $PAD_HEALTH_DIR, which pad_modes.gd sets to the folder
 * of its own log (/game/tmp), else beside this library.
 */
#include <dlfcn.h>
#include <elf.h>
#include <link.h>
#include <pthread.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

static void pgd_say(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
#define say pgd_say
#include "../../../padvm/padvm_health.h"
#undef say

#include <stdarg.h>
static void pgd_say(const char *fmt, ...)
{
    va_list ap;
    fputs("padvm_gd: ", stderr);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

static ssize_t (*pgd_real_write)(int, const void *, size_t);
static ssize_t (*pgd_real_read)(int, void *, size_t);
static ssize_t (*pgd_real_read_chk)(int, void *, size_t, size_t);
static int (*pgd_real_close)(int);
static volatile int pgd_board_fd = -1;

/* the board's fd is the tty the game's first board message goes to (padgate.c's pad_count_out) */
static void pgd_out(int fd, const void *b, ssize_t n)
{
    if (fd <= 2 || n <= 0 || ph_t0 < 0) return;
    if (fd != pgd_board_fd) {
        unsigned char c = *(const unsigned char *)b;
        if ((c != 0x3E && c != 0x3C) || !isatty(fd)) return;
        pgd_board_fd = fd;
    }
    ph_spk_out(fd, b, (size_t)n);
}

static ssize_t pgd_write(int fd, const void *b, size_t n)
{
    ssize_t w = pgd_real_write(fd, b, n);
    if (w > 0) pgd_out(fd, b, w);
    return w;
}

static ssize_t pgd_read(int fd, void *b, size_t n)
{
    ssize_t r = pgd_real_read(fd, b, n);
    if (r > 0 && fd == pgd_board_fd) ph_spk_in(fd, b, (long)r);
    return r;
}

static ssize_t pgd_read_chk(int fd, void *b, size_t n, size_t len)
{
    ssize_t r = pgd_real_read_chk(fd, b, n, len);
    if (r > 0 && fd == pgd_board_fd) ph_spk_in(fd, b, (long)r);
    return r;
}

static int pgd_close(int fd)
{
    if (fd == pgd_board_fd) pgd_board_fd = -1;
    return pgd_real_close(fd);
}

static const struct { const char *name; void *hook; void **real; } pgd_hooks[] = {
    { "write", (void *)pgd_write, (void **)&pgd_real_write },
    { "read", (void *)pgd_read, (void **)&pgd_real_read },
    { "__read_chk", (void *)pgd_read_chk, (void **)&pgd_real_read_chk },
    { "close", (void *)pgd_close, (void **)&pgd_real_close },
};
#define PGD_NHOOKS (int)(sizeof pgd_hooks / sizeof pgd_hooks[0])
static int pgd_patched;

/* the slot now holds the hook: its page made writable for the store (RELRO) and left so (the same page may hold
 * lazily bound slots ld.so still writes) */
static void pgd_set_slot(void **slot, void *hook)
{
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t page = (uintptr_t)slot & ~(uintptr_t)(pg - 1);
    if (mprotect((void *)page, (size_t)pg, PROT_READ | PROT_WRITE) != 0) return;
    __atomic_store_n(slot, hook, __ATOMIC_SEQ_CST);
    pgd_patched++;
}

static void pgd_relocs(ElfW(Addr) base, const ElfW(Rela) *r, size_t bytes, const ElfW(Sym) *sym, const char *str)
{
    size_t i, n = bytes / sizeof *r;
    int k;
    for (i = 0; i < n; i++) {
        unsigned long type = ELF64_R_TYPE(r[i].r_info);
        if (type != R_X86_64_JUMP_SLOT && type != R_X86_64_GLOB_DAT) continue;
        const char *name = str + sym[ELF64_R_SYM(r[i].r_info)].st_name;
        for (k = 0; k < PGD_NHOOKS; k++)
            if (strcmp(name, pgd_hooks[k].name) == 0 && *pgd_hooks[k].real)
                pgd_set_slot((void **)(base + r[i].r_offset), pgd_hooks[k].hook);
    }
}

/* the game program is the first object dl_iterate_phdr reports */
static int pgd_main(struct dl_phdr_info *info, size_t size, void *data)
{
    ElfW(Addr) base = info->dlpi_addr, jmprel = 0, rela = 0, symtab = 0, strtab = 0;
    size_t pltsz = 0, relasz = 0;
    const ElfW(Dyn) *d = NULL;
    int i;
    (void)size; (void)data;
    for (i = 0; i < info->dlpi_phnum; i++)
        if (info->dlpi_phdr[i].p_type == PT_DYNAMIC) d = (const ElfW(Dyn) *)(base + info->dlpi_phdr[i].p_vaddr);
    if (!d) return 1;
    for (; d->d_tag != DT_NULL; d++) {
        switch (d->d_tag) {
        case DT_JMPREL: jmprel = d->d_un.d_ptr; break;
        case DT_PLTRELSZ: pltsz = d->d_un.d_val; break;
        case DT_RELA: rela = d->d_un.d_ptr; break;
        case DT_RELASZ: relasz = d->d_un.d_val; break;
        case DT_SYMTAB: symtab = d->d_un.d_ptr; break;
        case DT_STRTAB: strtab = d->d_un.d_ptr; break;
        }
    }
    /* ld.so has already moved these by the load address, except where it could not (a read-only dynamic section) */
#define PGD_AT(p) ((p) && (p) < base ? (p) + base : (p))
    jmprel = PGD_AT(jmprel); rela = PGD_AT(rela); symtab = PGD_AT(symtab); strtab = PGD_AT(strtab);
    if (!symtab || !strtab) return 1;
    if (jmprel) pgd_relocs(base, (const ElfW(Rela) *)jmprel, pltsz, (const ElfW(Sym) *)symtab, (const char *)strtab);
    if (rela) pgd_relocs(base, (const ElfW(Rela) *)rela, relasz, (const ElfW(Sym) *)symtab, (const char *)strtab);
    return 1;
}

static void pgd_health_start(void)
{
    static int started;
    char dir[512];
    const char *env = getenv("PAD_HEALTH_DIR");
    Dl_info me;
    int k;
    if (started) return;
    started = 1;
    if (env && *env) {
        snprintf(dir, sizeof dir, "%s", env);
    } else if (dladdr((void *)pgd_health_start, &me) && me.dli_fname && strrchr(me.dli_fname, '/')) {
        snprintf(dir, sizeof dir, "%.*s", (int)(strrchr(me.dli_fname, '/') - me.dli_fname), me.dli_fname);
    } else {
        return;
    }
    /* the calls the game would have made: whatever its own lookup finds first (libc, or a preloaded library) */
    for (k = 0; k < PGD_NHOOKS; k++) *pgd_hooks[k].real = dlsym(RTLD_DEFAULT, pgd_hooks[k].name);
    ph_init(dir);
    dl_iterate_phdr(pgd_main, NULL);
    pgd_say("health: counting the board's messages (%d of the game's calls through us)", pgd_patched);
}
