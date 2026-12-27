/* padunity.c - load PAD's managed mode runtime into a Spooky Unity (Mono)
 * game without touching the game's files (PAD-1387; the runtime since PAD-1417).
 *
 * LD_PRELOADed into main.x86_64.  A constructor starts one thread that waits
 * for the game's Mono (libmonobdwgc-2.0.so, dlopen'd by UnityPlayer) to have
 * a domain with Assembly-CSharp in it, attaches to that domain, opens
 * PadModes.dll and calls PadModes.Loader.Init().  Everything after that is
 * managed code (PadModes.cs).
 *
 *   PADUNITY_DLL   the assembly (default: PadModes.dll beside this .so, then
 *                  PADUNITY_DLL_DEFAULT)
 *   PADUNITY_LOG   log file (default /game/logs/padunity.log)
 *
 * Children the game forks (bash, its housekeeping) inherit LD_PRELOAD; the
 * constructor does nothing unless the program is a Unity player.
 *
 * PAD-1675: padgate.c, the coil gate a video mode holds the ball with (write and Mono's write_serial pass through it).
 *
 * PAD-2135: RANDOM CLIPS (tools/jjp_emu/padclips.h).  The game opens a clip's .webm each time it plays it (seen on
 * Halloween's rig), from UnityPlayer.  A dllmap title loads this file only when Mono opens the board, long after
 * UnityPlayer was bound to libc's open, so an interposed open would never be called there: instead the import tables
 * (GOT) of every loaded library but libc, the loader and this one get our open/fopen, again every 2 s for libraries
 * loaded since.  Only while <PADMODES_DIR or modes/ beside this file>/clips.cfg names a clip.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <link.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#ifndef PADUNITY_DLL_DEFAULT
#define PADUNITY_DLL_DEFAULT "/var/tmp/pad_spooky/padunity/PadModes.dll"
#endif

typedef void MonoDomain, MonoImage, MonoAssembly, MonoClass, MonoMethod,
    MonoObject, MonoThread, MonoString;

static MonoDomain *(*p_root_domain)(void);
static MonoImage *(*p_image_loaded)(const char *);
static void (*p_domain_foreach)(void (*)(MonoDomain *, void *), void *);
static MonoThread *(*p_thread_attach)(MonoDomain *);
static int (*p_domain_set)(MonoDomain *, int);
static MonoAssembly *(*p_assembly_open)(MonoDomain *, const char *);
static MonoImage *(*p_assembly_image)(MonoAssembly *);
static MonoClass *(*p_class_from_name)(MonoImage *, const char *, const char *);
static MonoMethod *(*p_method_from_name)(MonoClass *, const char *, int);
static MonoObject *(*p_runtime_invoke)(MonoMethod *, void *, void **, MonoObject **);
static MonoString *(*p_object_to_string)(MonoObject *, MonoObject **);
static char *(*p_string_to_utf8)(MonoString *);
static const char *(*p_domain_name)(MonoDomain *);

static char log_path[512] = "/game/logs/padunity.log";
static char so_dir[512];

static void plog(const char *fmt, ...)
{
    FILE *f = fopen(log_path, "a");
    if (!f) return;
    struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts);
    struct tm tm; localtime_r(&ts.tv_sec, &tm);
    fprintf(f, "%02d:%02d:%02d.%03ld [native] ", tm.tm_hour, tm.tm_min,
            tm.tm_sec, ts.tv_nsec / 1000000);
    va_list ap; va_start(ap, fmt); vfprintf(f, fmt, ap); va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
#define say plog
#include "../../../padvm/padvm_health.h"   /* PAD-1796: health counts and crash records */
#undef say
#include "padgate.c"           /* PAD-1675: the ball held while a video mode plays */

/* ---- PAD-2135: random clips -------------------------------------------------------------------------------- */
#include <elf.h>
#include <fcntl.h>
#include <sys/mman.h>
#define PCL_LOG plog
#include "../../../jjp_emu/padclips.h"
#define PTH_LOG plog
#include "../../../jjp_emu/padthemes.h"            /* PAD-2497 */

static int (*pu_r_open)(const char *, int, ...), (*pu_r_open64)(const char *, int, ...);
static int (*pu_r_open2)(const char *, int), (*pu_r_open64_2)(const char *, int);
static int (*pu_r_openat)(int, const char *, int, ...), (*pu_r_openat64)(int, const char *, int, ...);
static FILE *(*pu_r_fopen)(const char *, const char *), *(*pu_r_fopen64)(const char *, const char *);
#define PU_SWAP(p) do { const char *alt_ = pth_map(p); if (!alt_) alt_ = pcl_map(p); if (alt_) p = alt_; } while (0)
#define PU_MODE(fl) int mode = 0; if ((fl) & (O_CREAT | O_TMPFILE)) { va_list ap; va_start(ap, fl); mode = va_arg(ap, int); va_end(ap); }
static int pu_open(const char *p, int fl, ...) { PU_MODE(fl); PU_SWAP(p); return pu_r_open(p, fl, mode); }
static int pu_open64(const char *p, int fl, ...) { PU_MODE(fl); PU_SWAP(p); return pu_r_open64(p, fl, mode); }
static int pu_open2(const char *p, int fl) { PU_SWAP(p); return pu_r_open2(p, fl); }
static int pu_open64_2(const char *p, int fl) { PU_SWAP(p); return pu_r_open64_2(p, fl); }
static int pu_openat(int d, const char *p, int fl, ...) { PU_MODE(fl); PU_SWAP(p); return pu_r_openat(d, p, fl, mode); }
static int pu_openat64(int d, const char *p, int fl, ...) { PU_MODE(fl); PU_SWAP(p); return pu_r_openat64(d, p, fl, mode); }
static FILE *pu_fopen(const char *p, const char *m) { PU_SWAP(p); return pu_r_fopen(p, m); }
static FILE *pu_fopen64(const char *p, const char *m) { PU_SWAP(p); return pu_r_fopen64(p, m); }

static const struct { const char *name; void *ours; void **real; } pu_hooks[] = {
    { "open", (void *)pu_open, (void **)&pu_r_open }, { "open64", (void *)pu_open64, (void **)&pu_r_open64 },
    { "__open_2", (void *)pu_open2, (void **)&pu_r_open2 }, { "__open64_2", (void *)pu_open64_2, (void **)&pu_r_open64_2 },
    { "openat", (void *)pu_openat, (void **)&pu_r_openat }, { "openat64", (void *)pu_openat64, (void **)&pu_r_openat64 },
    { "fopen", (void *)pu_fopen, (void **)&pu_r_fopen }, { "fopen64", (void *)pu_fopen64, (void **)&pu_r_fopen64 },
};
#define PU_NHOOK ((int)(sizeof pu_hooks / sizeof pu_hooks[0]))
#define PU_SEEN 256
static uintptr_t pu_seen[PU_SEEN];
static int pu_nseen, pu_patched;

static void pu_patch_rel(uintptr_t base, const ElfW(Rela) *rel, size_t n, const ElfW(Sym) *symtab, const char *strtab)
{
    long pg = sysconf(_SC_PAGESIZE);
    for (size_t i = 0; i < n; i++) {
        unsigned t = ELF64_R_TYPE(rel[i].r_info);
        if (t != R_X86_64_JUMP_SLOT && t != R_X86_64_GLOB_DAT) continue;
        const char *nm = strtab + symtab[ELF64_R_SYM(rel[i].r_info)].st_name;
        for (int h = 0; h < PU_NHOOK; h++) {
            if (strcmp(nm, pu_hooks[h].name) || !*pu_hooks[h].real) continue;
            void **slot = (void **)(base + rel[i].r_offset);
            if (*slot == pu_hooks[h].ours) break;
            uintptr_t a = (uintptr_t)slot & ~(uintptr_t)(pg - 1);
            if (mprotect((void *)a, (size_t)pg * 2, PROT_READ | PROT_WRITE)) break;   /* RELRO pages stay writable */
            *slot = pu_hooks[h].ours;
            pu_patched++;
            break;
        }
    }
}

static int pu_each(struct dl_phdr_info *i, size_t sz, void *self)
{
    (void)sz;
    const char *n = i->dlpi_name ? i->dlpi_name : "";
    if (!*n || i->dlpi_addr == (uintptr_t)self || strstr(n, "/libc.so") || strstr(n, "/libc-") || strstr(n, "ld-linux")
        || strstr(n, "linux-vdso") || strstr(n, "padunity")) return 0;
    for (int k = 0; k < pu_nseen; k++) if (pu_seen[k] == i->dlpi_addr) return 0;
    if (pu_nseen < PU_SEEN) pu_seen[pu_nseen++] = i->dlpi_addr;
    const ElfW(Dyn) *dyn = NULL;
    for (int k = 0; k < i->dlpi_phnum; k++) if (i->dlpi_phdr[k].p_type == PT_DYNAMIC) dyn = (const void *)(i->dlpi_addr + i->dlpi_phdr[k].p_vaddr);
    if (!dyn) return 0;
    const ElfW(Sym) *symtab = NULL; const char *strtab = NULL;
    const ElfW(Rela) *jmprel = NULL, *rela = NULL; size_t njmp = 0, nrela = 0;
    for (; dyn->d_tag != DT_NULL; dyn++) {
        uintptr_t v = dyn->d_un.d_ptr;
        switch (dyn->d_tag) {
        case DT_SYMTAB: symtab = (const void *)v; break;
        case DT_STRTAB: strtab = (const void *)v; break;
        case DT_JMPREL: jmprel = (const void *)v; break;
        case DT_PLTRELSZ: njmp = dyn->d_un.d_val / sizeof(ElfW(Rela)); break;
        case DT_RELA: rela = (const void *)v; break;
        case DT_RELASZ: nrela = dyn->d_un.d_val / sizeof(ElfW(Rela)); break;
        }
    }
    if (!symtab || !strtab) return 0;
    /* d_ptr is the address already relocated by the loader on glibc (absolute), or an offset on a few others */
    if ((uintptr_t)symtab < i->dlpi_addr) { symtab = (const void *)((uintptr_t)symtab + i->dlpi_addr); strtab += i->dlpi_addr;
        if (jmprel) jmprel = (const void *)((uintptr_t)jmprel + i->dlpi_addr);
        if (rela) rela = (const void *)((uintptr_t)rela + i->dlpi_addr);
    }
    if (jmprel) pu_patch_rel(i->dlpi_addr, jmprel, njmp, symtab, strtab);
    if (rela) pu_patch_rel(i->dlpi_addr, rela, nrela, symtab, strtab);
    return 0;
}

static void *pu_clips(void *arg)
{
    (void)arg;
    for (int h = 0; h < PU_NHOOK; h++) *pu_hooks[h].real = dlsym(RTLD_NEXT, pu_hooks[h].name);
    Dl_info di; uintptr_t self = 0;
    if (dladdr((void *)pu_clips, &di)) self = (uintptr_t)di.dli_fbase;
    for (int t = 0;; t++) {
        int before = pu_patched;
        dl_iterate_phdr(pu_each, (void *)self);
        if (pu_patched != before) plog("random clips: %d import(s) now open through us", pu_patched);
        sleep(t < 60 ? 2 : 10);
    }
    return NULL;
}

static void pu_clips_start(void)
{
    const char *d = getenv("PADMODES_DIR");
    char dir[600];
    if (d && *d) snprintf(dir, sizeof dir, "%s", d);
    else snprintf(dir, sizeof dir, "%s/modes", so_dir);
    char st[600];                                   /* PadThemes.cs writes the theme on now there */
    snprintf(st, sizeof st, "%s/.pad_theme", getenv("HOME") ? getenv("HOME") : "/tmp");
    int th = pth_load(dir, st);
    if (th) plog("themes: %d file(s); theme %d on", th, pth_now());
    if (!pcl_load(dir) && !th) return;
    pthread_t t;
    pthread_attr_t at; pthread_attr_init(&at);
    pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    pthread_create(&t, &at, pu_clips, NULL);
}

static char mono_path[512];
static int find_mono(struct dl_phdr_info *i, size_t n, void *d)
{
    (void)n; (void)d;
    if (i->dlpi_name && strstr(i->dlpi_name, "libmonobdwgc")) {
        snprintf(mono_path, sizeof mono_path, "%s", i->dlpi_name);
        return 1;
    }
    return 0;
}

#define SYM(var, name) if (!(*(void **)&var = dlsym(h, name))) { plog("no %s", name); return -1; }
static int bind_mono(void *h)
{
    SYM(p_root_domain, "mono_get_root_domain");
    SYM(p_image_loaded, "mono_image_loaded");
    SYM(p_domain_foreach, "mono_domain_foreach");
    SYM(p_thread_attach, "mono_thread_attach");
    SYM(p_domain_set, "mono_domain_set");
    SYM(p_assembly_open, "mono_domain_assembly_open");
    SYM(p_assembly_image, "mono_assembly_get_image");
    SYM(p_class_from_name, "mono_class_from_name");
    SYM(p_method_from_name, "mono_class_get_method_from_name");
    SYM(p_runtime_invoke, "mono_runtime_invoke");
    SYM(p_object_to_string, "mono_object_to_string");
    SYM(p_string_to_utf8, "mono_string_to_utf8");
    SYM(p_domain_name, "mono_domain_get_friendly_name");
    return 0;
}

/* Unity runs scripts in a child domain ("Unity Child Domain") on some
 * versions and in the root domain on others: take the last one created. */
static MonoDomain *last_domain;
static void each_domain(MonoDomain *d, void *u)
{
    (void)u;
    plog("domain %p \"%s\"", d, p_domain_name ? p_domain_name(d) : "?");
    last_domain = d;
}

static void *loader(void *arg)
{
    (void)arg;
    void *h = NULL;
    for (int t = 0; t < 1200 && !h; t++) {       /* up to 10 min */
        if (dl_iterate_phdr(find_mono, NULL))
            h = dlopen(mono_path, RTLD_NOW | RTLD_NOLOAD);
        if (!h) usleep(500000);
    }
    if (!h) { plog("Mono never loaded (IL2CPP build?)"); return NULL; }
    plog("Mono is %s", mono_path);
    if (bind_mono(h)) return NULL;
    for (;;) {                       /* the game's scripts are loaded */
        if (p_root_domain() && p_image_loaded("Assembly-CSharp")) break;
        usleep(200000);
    }
    usleep(500000);
    p_domain_foreach(each_domain, NULL);
    MonoDomain *dom = last_domain ? last_domain : p_root_domain();
    p_thread_attach(dom);
    p_domain_set(dom, 0);

    const char *dll = getenv("PADUNITY_DLL");
    char beside[600];
    if (!dll) {
        snprintf(beside, sizeof beside, "%s/PadModes.dll", so_dir);
        dll = access(beside, R_OK) == 0 ? beside : PADUNITY_DLL_DEFAULT;
    }
    MonoAssembly *a = p_assembly_open(dom, dll);
    if (!a) { plog("cannot open %s", dll); return NULL; }
    MonoClass *k = p_class_from_name(p_assembly_image(a), "PadModes", "Loader");
    MonoMethod *m = k ? p_method_from_name(k, "Init", 0) : NULL;
    if (!m) { plog("PadModes.Loader.Init not in %s", dll); return NULL; }
    plog("calling PadModes.Loader.Init from %s in domain %p", dll, dom);
    MonoObject *exc = NULL;
    p_runtime_invoke(m, NULL, NULL, &exc);
    if (exc) {
        MonoString *s = p_object_to_string(exc, NULL);
        plog("Init threw: %s", s ? p_string_to_utf8(s) : "?");
    }
    /* Stay attached (the managed side keeps its own threads); park. */
    for (;;) pause();
    return NULL;
}

__attribute__((constructor)) static void padunity_init(void)
{
    char exe[512] = {0};
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    const char *base = strrchr(exe, '/'); base = base ? base + 1 : exe;
    if (strcmp(base, "main.x86_64")) return;       /* not the game's player (topper...) */
    const char *l = getenv("PADUNITY_LOG");
    if (l && *l) snprintf(log_path, sizeof log_path, "%s", l);
    Dl_info di;
    if (dladdr((void *)padunity_init, &di) && di.dli_fname) {
        snprintf(so_dir, sizeof so_dir, "%s", di.dli_fname);
        char *s = strrchr(so_dir, '/'); if (s) *s = 0;
    }
    plog("preloaded into %s (pid %d)", exe, (int)getpid());
    char dir[512];                                  /* the health files go beside the log */
    snprintf(dir, sizeof dir, "%s", log_path);
    char *s = strrchr(dir, '/');
    if (s) { *s = 0; ph_handled_ok = 1; ph_init(dir); }
    pu_clips_start();                               /* PAD-2135 */
    pthread_t t;
    pthread_attr_t at; pthread_attr_init(&at);
    pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    pthread_create(&t, &at, loader, NULL);
}
