/* fh2_stub.c - starts PAD's custom modes in Funhouse 2.0's game program (PAD-2516): totan_stub.c's work, for a 32-bit
 * ARM program.
 *
 * The library and the project's modes follow the stock file, and this piece of code is in a segment of its own after
 * them.  The program's first start-up routine (the first entry of .init_array) is turned to it: it copies the library
 * to memory, opens it with the dlopen of the libc already loaded, and goes on to the real routine.  Whatever it cannot
 * do it skips: the game then starts as the stock game.
 *
 * Built by build_fh2.py into prebuilt/fh2_stub.bin: one block with no fixed addresses and no data of its own.
 * mkfh2modes.py embed() fills in the three numbers at stub_numbers.
 */
#include <stdint.h>

/* the few parts of elf.h this needs: the compiler has none for a block without a C library */
typedef struct { uint32_t d_tag; union { uint32_t d_ptr; } d_un; } Elf32_Dyn;
typedef struct { uint32_t st_name, st_value, st_size; uint8_t st_info, st_other; uint16_t st_shndx; } Elf32_Sym;
#define ELF32_ST_TYPE(i) ((i) & 15)
#define STT_FUNC 2
#define DT_STRTAB 5
#define DT_SYMTAB 6
#define DT_DEBUG 21
#define DT_GNU_HASH 0x6ffffef5

#define AT_FDCWD_ -100

__asm__(
    ".section .text.entry,\"ax\"\n"
    ".arm\n"
    ".globl _start\n"
    "_start:\n"
    "    b 1f\n"
    "stub_numbers:\n"
    "    .word 0x32484650, 0, 0\n"             /* this block's address, the routine's, _DYNAMIC's: from the start */
    "1:  push {r0, r1, r2, r3, r4, lr}\n"
    "    adr r0, _start\n"
    "    adr r1, stub_numbers\n"
    "    ldr r2, [r1]\n"
    "    sub r0, r0, r2\n"
    "    mov r4, r0\n"
    "    bl stub_load\n"
    "    adr r1, stub_numbers\n"
    "    ldr r12, [r1, #4]\n"
    "    add r12, r12, r4\n"
    "    pop {r0, r1, r2, r3, r4, lr}\n"
    "    bx r12\n"
    ".text\n");

struct tail { uint64_t stock, lib_at, lib_len, data_at, data_len; char mark[8]; };
struct debug { int version; void *map; };
struct map { uintptr_t addr; char *name; Elf32_Dyn *ld; struct map *next; };

static long sys6(long n, long a, long b, long c, long d, long e, long f)
{
    register long r7 __asm__("r7") = n, r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c,
                  r3 __asm__("r3") = d, r4 __asm__("r4") = e, r5 __asm__("r5") = f;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5) : "memory", "cc");
    return r0;
}
#define sys4(n, a, b, c, d) sys6(n, a, b, c, d, 0, 0)
#define SYS_close 6
#define SYS_lseek 19
#define SYS_pread64 180
#define SYS_sendfile 187
#define SYS_openat 322
#define SYS_memfd_create 385

static int same(const char *a, const char *b) { while (*a && *a == *b) a++, b++; return *a == *b; }

static uintptr_t find(const struct map *m, const char *want)
{
    uint32_t h = 5381;
    const char *p;
    for (p = want; *p; p++) h = h * 33 + (uint8_t)*p;
    for (; m; m = m->next) {
        const Elf32_Dyn *d;
        const uint32_t *hash = 0, *bucket, *chain;
        const Elf32_Sym *sym = 0;
        const char *str = 0;
        uint32_t i;
        if (!m->ld) continue;
        for (d = m->ld; d->d_tag; d++) {
            uintptr_t v = d->d_un.d_ptr < m->addr ? d->d_un.d_ptr + m->addr : d->d_un.d_ptr;
            if (d->d_tag == DT_GNU_HASH) hash = (const uint32_t *)v;
            else if (d->d_tag == DT_SYMTAB) sym = (const Elf32_Sym *)v;
            else if (d->d_tag == DT_STRTAB) str = (const char *)v;
        }
        if (!hash || !sym || !str || !hash[0]) continue;
        bucket = hash + 4 + hash[2];
        chain = bucket + hash[0];
        if ((i = bucket[h % hash[0]]) < hash[1]) continue;
        for (;; i++) {
            uint32_t c = chain[i - hash[1]];
            if ((c | 1) == (h | 1) && sym[i].st_shndx && ELF32_ST_TYPE(sym[i].st_info) == STT_FUNC &&
                same(str + sym[i].st_name, want)) return m->addr + sym[i].st_value;
            if (c & 1) break;
        }
    }
    return 0;
}

__attribute__((used)) void stub_load(uintptr_t base, const uint32_t *numbers)
{
    const Elf32_Dyn *d = (const Elf32_Dyn *)(base + numbers[2]);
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
    if (size < (long)sizeof t || sys6(SYS_pread64, in, (long)&t, sizeof t, 0, size - (long)sizeof t, 0) != (long)sizeof t) goto no;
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
