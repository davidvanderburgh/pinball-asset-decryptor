/* s1heard.c - which recordings a Spike 1 game starts, for the app's Sound and video log (PAD-2754).
 *
 * A Spike 1 program is a static ARMv5 ELF: nothing can be preloaded into it. s1heard.py puts this, as one flat piece
 * that runs wherever it lies, into the RIG'S COPY of the program and turns the game's calls through it:
 *
 *   later titles   sys_flash_memory_decode_location_pdi(place in image.bin, bank*, offset*), where the sound script's
 *                  play step calls it: the place is the recording's
 *   2012 titles    LL_SOUND_Play(channel, wave, rate, volume) and the list a sequence hands on
 *
 * Each start is one line in /dump/played.jsonl, opened without O_CREAT: no file (a run without the log) costs one
 * system call. Plain system calls only, no library, no data of its own. Built by `python s1heard.py build` (zig).
 */
typedef unsigned int u32;
typedef unsigned long long u64;

__asm__(
    ".section .head,\"ax\",%progbits\n"
    "b s1_place\n"                          /* +0   in place of the decode function */
    "b s1_wave\n"                           /* +4   in place of LL_SOUND_Play */
    "b s1_list\n"                           /* +8   in place of LL_SOUND_PlaySequence */
    "their_place: .word 0\n"                /* +12  the game's own three, filled in by s1heard.py */
    "their_wave:  .word 0\n"
    "their_list:  .word 0\n"
    "file: .space 32\n"                     /* +24  what \"f\" says */
    ".text\n"
    "s1_place: push {r0-r4, lr}\n bl s1_note_place\n pop {r0-r4, lr}\n ldr ip, their_place\n bx ip\n"
    "s1_wave:  push {r0-r4, lr}\n mov r0, r1\n bl s1_note_wave\n pop {r0-r4, lr}\n ldr ip, their_wave\n bx ip\n"
    "s1_list:  push {r0-r4, lr}\n mov r0, r1\n bl s1_note_list\n pop {r0-r4, lr}\n ldr ip, their_list\n bx ip\n"
    "s1_file:  adr r0, 1f\n ldr r1, [r0]\n add r0, r0, r1\n bx lr\n 1: .word file - 1b\n");
const char *s1_file(void);

static long call3(long n, long a, long b, long c)
{
    register long r7 __asm__("r7") = n, r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2) : "memory");
    return r0;
}

static char *digits(char *p, u64 v, int least)
{
    u64 ten = 1;
    int n = 1;
    while (n < 19 && ((ten << 3) + (ten << 1) <= v || n < least)) { ten = (ten << 3) + (ten << 1); n++; }
    while (n--) {                           /* no division: ARMv5 has none, and no library is here to do it */
        char d = '0';
        u64 t = 1;
        for (int i = 0; i < n; i++) t = (t << 3) + (t << 1);
        while (v >= t) { v -= t; d++; }
        *p++ = d;
    }
    return p;
}

static char *put(char *p, const char *s) { while (*s) *p++ = *s++; return p; }

static void note(int wave, u64 v)
{
    char path[24], line[160], *p = line;
    long ts[2];
    *put(path, "/dump/played.jsonl") = 0;
    long fd = call3(5, (long)path, 1 | 02000 | 04000, 0);          /* open, O_WRONLY | O_APPEND | O_NONBLOCK */
    if (fd < 0) return;
    call3(263, 0, (long)ts, 0);                                     /* clock_gettime, CLOCK_REALTIME */
    p = put(p, "{\"s\":");
    p = digits(p, (u32)ts[0], 1);
    *p++ = '.';
    p = digits(p, (u32)ts[1], 9);
    p = put(p, ",\"k\":\"sound\",\"f\":\"");
    p = put(p, s1_file());
    p = put(p, wave ? "\",\"id\":" : "\",\"at\":");
    p = digits(p, v, 1);
    p = put(p, "}\n");
    call3(4, fd, (long)line, p - line);                             /* write */
    call3(6, fd, 0, 0);                                             /* close */
}

void s1_note_place(u64 at) { note(0, at); }
void s1_note_wave(u32 wave) { if (wave) note(1, wave); }
/* a sequence: the mixer starts each by itself as the one before it ends */
void s1_note_list(const u32 *waves)
{
    if (!waves) return;
    for (int i = 0; i < 8 && waves[i]; i++) note(1, waves[i]);
}
