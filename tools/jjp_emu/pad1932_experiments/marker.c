/* Freestanding preinit payload: proves a DT_PREINIT_ARRAY entry fires before
   library inits. Raw syscalls only (libc is not initialized at preinit time). */
static long scall(long n, long a, long b, long c) {
    long r;
    register long r10 asm("r10") = 0;
    asm volatile("syscall" : "=a"(r)
                 : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10)
                 : "rcx", "r11", "memory");
    return r;
}
/* the preinit entry */
void payload_entry(void) {
    const char *path = "/jjpe/temp/padpreinit.log";
    const char *msg = "PREINIT RAN\n";
    /* open(path, O_WRONLY|O_CREAT|O_APPEND, 0644) = 1|0x40|0x400 = 0x441 */
    long fd = scall(2, (long)path, 0x441, 0x1a4);
    if (fd < 0) {
        path = "/tmp/padpreinit.log";
        fd = scall(2, (long)path, 0x441, 0x1a4);
    }
    if (fd >= 0) {
        int n = 0; while (msg[n]) n++;
        scall(1, fd, (long)msg, n);
        scall(3, fd, 0, 0);
    }
}
