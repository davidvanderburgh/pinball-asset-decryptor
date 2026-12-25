/* totan_stub.c - starts PAD's custom modes in Tales of the Arabian Nights' game program (PAD-2384).
 *
 * A Pedretti update copies the game program (pp) and three files of game data to the machine and nothing else, so the
 * modes travel inside pp: the library and the project's modes follow the stock file, and this piece of code goes in the
 * unused room after its first segment, run in place of the program's own _init.  It copies the library to memory,
 * opens it with the dlopen of the libc already loaded, and goes on to the real _init.  Whatever it cannot do it skips:
 * the game then starts as the stock game.
 *
 * Built by build_totan.py into prebuilt/totan_stub.bin: one block with no fixed addresses and no data of its own.
 * mkpedmodes.py embed() fills in the three numbers at STUB_NUMBERS.
 */
#include <stdint.h>

/* the few parts of elf.h this needs: the compiler has none for a block without a C library */
typedef struct { uint64_t d_tag; union { uint64_t d_ptr; } d_un; } Elf64_Dyn;
typedef struct { uint32_t st_name; uint8_t st_info, st_other; uint16_t st_shndx; uint64_t st_value, st_size; } Elf64_Sym;
#define ELF64_ST_TYPE(i) ((i) & 15)
#define STT_FUNC 2
#define DT_STRTAB 5
#define DT_SYMTAB 6
#define DT_DEBUG 21
#define DT_GNU_HASH 0x6ffffef5

#define AT_FDCWD_ -100

__asm__(
    ".section .text.entry,\"ax\"\n"
    ".globl _start\n"
    "_start:\n"
    "    b 1f\n"
    "    .balign 8\n"
    "stub_numbers:\n"
    "    .quad 0x3130424455545350, 0, 0\n"       /* this block's address, _init's, _DYNAMIC's: all from pp's start */
    "1:  stp x29, x30, [sp, #-48]!\n"
    "    stp x0, x1, [sp, #16]\n"
    "    str x2, [sp, #32]\n"
    "    adr x0, _start\n"
    "    adr x1, stub_numbers\n"
    "    ldr x2, [x1]\n"
    "    sub x0, x0, x2\n"
    "    bl stub_load\n"
    "    adr x16, _start\n"
    "    adr x17, stub_numbers\n"
    "    ldp x9, x10, [x17]\n"
    "    sub x16, x16, x9\n"
    "    add x16, x16, x10\n"
    "    ldp x0, x1, [sp, #16]\n"
    "    ldr x2, [sp, #32]\n"
    "    ldp x29, x30, [sp], #48\n"
    "    br x16\n"
    ".text\n");

struct tail { uint64_t stock, lib_at, lib_len, data_at, data_len; char mark[8]; };
struct debug { int version; void *map; };
struct map { uintptr_t addr; char *name; Elf64_Dyn *ld; struct map *next; };

static long sys4(long n, long a, long b, long c, long d)
{
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c,
                  x3 __asm__("x3") = d;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory", "cc");
    return x0;
}
#define SYS_openat 56
#define SYS_close 57
#define SYS_lseek 62
#define SYS_pread 67
#define SYS_sendfile 71
#define SYS_memfd_create 279

static int same(const char *a, const char *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

static uintptr_t find(const struct map *m, const char *want)
{
    uint32_t h = 5381;
    const char *p;
    for (p = want; *p; p++) h = h * 33 + (uint8_t)*p;
    for (; m; m = m->next) {
        const Elf64_Dyn *d;
        const uint32_t *hash = 0, *bucket, *chain;
        const Elf64_Sym *sym = 0;
        const char *str = 0;
        uint32_t i;
        if (!m->ld) continue;
        for (d = m->ld; d->d_tag; d++) {
            uintptr_t v = d->d_un.d_ptr < m->addr ? d->d_un.d_ptr + m->addr : d->d_un.d_ptr;
            if (d->d_tag == DT_GNU_HASH) hash = (const uint32_t *)v;
            else if (d->d_tag == DT_SYMTAB) sym = (const Elf64_Sym *)v;
            else if (d->d_tag == DT_STRTAB) str = (const char *)v;
        }
        if (!hash || !sym || !str || !hash[0]) continue;
        bucket = hash + 4 + 2 * hash[2];
        chain = bucket + hash[0];
        if ((i = bucket[h % hash[0]]) < hash[1]) continue;
        for (;; i++) {
            uint32_t c = chain[i - hash[1]];
            if ((c | 1) == (h | 1) && sym[i].st_shndx && ELF64_ST_TYPE(sym[i].st_info) == STT_FUNC &&
                same(str + sym[i].st_name, want)) return m->addr + sym[i].st_value;
            if (c & 1) break;
        }
    }
    return 0;
}

__attribute__((used)) void stub_load(uintptr_t base, const uint64_t *numbers)
{
    const Elf64_Dyn *d = (const Elf64_Dyn *)(base + numbers[2]);
    const struct debug *dbg = 0;
    void *(*open_lib)(const char *, int);
    struct tail t;
    char path[32];
    const char *from = "/proc/self/fd/";
    long in, out, size, at, got, left;
    int i, k;
    for (; d->d_tag; d++) if (d->d_tag == DT_DEBUG) dbg = (const struct debug *)d->d_un.d_ptr;
    if (!dbg || !dbg->map) return;
    open_lib = (void *(*)(const char *, int))find(dbg->map, "dlopen");
    if (!open_lib) return;
    in = sys4(SYS_openat, AT_FDCWD_, (long)"/proc/self/exe", 02000000, 0);
    if (in < 0) return;
    size = sys4(SYS_lseek, in, 0, 2, 0);
    if (size < (long)sizeof t || sys4(SYS_pread, in, (long)&t, sizeof t, size - (long)sizeof t) != (long)sizeof t) goto no;
    if (*(const uint64_t *)(const void *)t.mark != 0x53454c5552444150ull) goto no;      /* "PADRULES" */
    if (t.lib_at > (uint64_t)size || !t.lib_len || t.lib_len > (uint64_t)size - t.lib_at) goto no;
    out = sys4(SYS_memfd_create, (long)"pad_rules", 0, 0, 0);
    if (out < 0) goto no;
    for (at = (long)t.lib_at, left = (long)t.lib_len; left > 0; left -= got) {
        got = sys4(SYS_sendfile, out, in, (long)&at, left);
        if (got <= 0) { sys4(SYS_close, out, 0, 0, 0); goto no; }
    }
    for (i = 0; from[i]; i++) path[i] = from[i];
    for (k = 10000; k > 1 && out < k; k /= 10) ;
    for (; k; k /= 10) path[i++] = (char)('0' + out / k % 10);
    path[i] = 0;
    open_lib(path, 0x102);               /* RTLD_NOW | RTLD_GLOBAL */
    sys4(SYS_close, out, 0, 0, 0);
no:
    sys4(SYS_close, in, 0, 0, 0);
}
