/*
 * ramdump.c - a rig probe (PAD-1676): the WPC 6809's memory on request.
 *
 * Preloaded in front of the shim (CGC_PRELOAD=.../ramdump.so run_game.sh): while the game runs, a file
 * /tmp/pad_ramdump.req (the rig's private /tmp: $CGC_RIG/tmp) makes it write the program's CPU1Memory (the 6809's
 * 64 KiB address space; RAM is 0x0000-0x1FFF) to /tmp/pad_ram.bin and remove the request.  A line "w ADDR HEX..." in
 * the request writes those bytes first (proving an address by changing it).  Never goes on a card.
 */
#define _DEFAULT_SOURCE
#include <elf.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static uint8_t *mem;

static uint32_t find(const char *want)
{
    int fd = open("/proc/self/exe", O_RDONLY);
    uint32_t got = 0;
    if (fd < 0) return 0;
    off_t size = lseek(fd, 0, SEEK_END);
    uint8_t *m = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return 0;
    Elf32_Ehdr *eh = (Elf32_Ehdr *)m;
    Elf32_Shdr *sh = (Elf32_Shdr *)(m + eh->e_shoff);
    for (int i = 0; i < eh->e_shnum && !got; i++) {
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        Elf32_Sym *s = (Elf32_Sym *)(m + sh[i].sh_offset);
        const char *str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (unsigned k = 0; k < sh[i].sh_size / sizeof(Elf32_Sym); k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) { got = s[k].st_value; break; }
    }
    munmap(m, size);
    return got;
}

static void *poll_thread(void *u)
{
    (void)u;
    for (;;) {
        FILE *r = fopen("/tmp/pad_ramdump.req", "r");
        if (r) {
            char line[512];
            while (fgets(line, sizeof line, r)) {
                unsigned a, v;
                char *p = line;
                int n;
                if (sscanf(p, "w %x%n", &a, &n) != 1) continue;
                p += n;
                while (sscanf(p, " %2x%n", &v, &n) == 1 && a < 0x2000) { mem[a++] = (uint8_t)v; p += n; }
            }
            fclose(r);
            FILE *o = fopen("/tmp/pad_ram.tmp", "wb");
            if (o) { fwrite(mem, 1, 0x10000, o); fclose(o); rename("/tmp/pad_ram.tmp", "/tmp/pad_ram.bin"); }
            unlink("/tmp/pad_ramdump.req");
        }
        usleep(50000);
    }
    return NULL;
}

__attribute__((constructor)) static void start(void)
{
    char exe[256];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    pthread_t t;
    if (n <= 0) return;
    exe[n] = 0;
    if (!strstr(exe, "emumm")) return;
    mem = (uint8_t *)(uintptr_t)find("CPU1Memory");
    if (mem) pthread_create(&t, NULL, poll_thread, NULL);
}
