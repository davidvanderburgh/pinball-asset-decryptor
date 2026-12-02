/* padvm_py.c - a door into a frozen Python game for PAD's video mode runtime (PAD-1677, epic PAD-1654).
 *
 * Dutch Pinball's The Big Lebowski is a PyInstaller build (Python 2.7, pygame on SDL 1.2): its program reads no
 * PYTHONPATH and no sitecustomize, so nothing of ours can be imported the usual way. This object is preloaded into it
 * (the multi-boot `start` script on the machine, run_game.sh in the emulator) and does one thing: the first time a
 * process's main thread sleeps with its interpreter up (select: time.sleep, every pass of the game's loops) it takes
 * the interpreter's lock and runs $PADVM_DIR/padvm_proc.py in the game's own interpreter, once. Everything else - the
 * buttons, the flippers, the ball, the play, the picture, the score - is that Python file's (tools/padvm/padvm_proc.py),
 * through the game's own procgame objects. It never fails the game: no folder, no file, no interpreter = nothing.
 *
 * PAD-1796: it also keeps the machine's health counts and crash records (padvm_health.h, the same files as the other
 * makers' runtimes). padvm_proc.py feeds it through ctypes: padvm_health_init once, padvm_health_switch with every
 * switch event procgame hands the game, padvm_health_coil with every coil the game fires, padvm_health_error with an
 * error nothing in the game caught. American Pinball's machine loads this file with ctypes for that alone.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <time.h>

#define HOOK __attribute__((visibility("default")))

/* ------------------------------------------------------------------------ PAD-1796: health counts, crash records */
static char say_path[720];
static void say(const char *fmt, ...)
{
    char line[600];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    fprintf(stderr, "padvm: %s\n", line);
    FILE *f = say_path[0] ? fopen(say_path, "a") : NULL;
    if (f) { fprintf(f, "%s\n", line); fclose(f); }
}

static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

#include "padvm_health.h"

HOOK void padvm_health_init(const char *dir)
{
    if (!dir || !*dir || ph_t0 >= 0) return;
    snprintf(say_path, sizeof say_path, "%s/padvm.log", dir);
    ph_init(dir);
}

/* procgame hands the game edges (a switch closed or opened): each one counts */
HOOK void padvm_health_switch(int sw, int on)
{
    if (ph_t0 < 0 || sw < 0 || sw >= PH_NSW) return;
    pthread_mutex_lock(&ph_mx);
    ph_seen[sw] = 1;
    ph_lv[sw] = (unsigned char)!on;
    ph_switch(sw, on ? 1 : 0);
    pthread_mutex_unlock(&ph_mx);
}

/* a coil the game fired: hold 0 a pulse, 1 held on */
HOOK void padvm_health_coil(int d, int hold)
{
    if (ph_t0 < 0 || d < 0 || d >= PH_NDRV) return;
    pthread_mutex_lock(&ph_mx);
    if (hold) ph_holds[d]++; else ph_pulses[d]++;
    ph_drv_t[d] = ph_up();
    ph_fire_total++;
    pthread_mutex_unlock(&ph_mx);
}

/* an error in the game's Python that nothing caught: the game ends without a signal */
HOOK void padvm_health_error(const char *what)
{
    if (ph_t0 < 0) return;
    pthread_mutex_lock(&ph_mx);
    ph_crashes++;
    FILE *f = fopen(ph_crash_path, "a");
    if (f) {
        char st[32]; ph_stamp(st, sizeof st);
        fprintf(f, "[crash] %s %s pid %d: an error in the game's code, up %.0f s\n", st, ph_prog, (int)getpid(), ph_up());
        fprintf(f, "  %s\n", what ? what : "?");
        fprintf(f, "  last switch edges:");
        for (unsigned long k = ph_sw_total > 16 ? ph_sw_total - 16 : 0; k < ph_sw_total; k++)
            fprintf(f, " %.0f %c%d", ph_last[k % 16].t * 1000, ph_last[k % 16].on ? '+' : '-', ph_last[k % 16].sw);
        fprintf(f, "\n");
        fclose(f);
    }
    ph_write();
    pthread_mutex_unlock(&ph_mx);
}

static int done;

static void run_once(void)
{
    if (done) return;
    done = 1;
    const char *dir = getenv("PADVM_DIR");
    if (!dir || !*dir) return;
    char path[700], code[1600];
    snprintf(path, sizeof path, "%s/padvm_proc.py", dir);
    if (access(path, R_OK)) { fprintf(stderr, "padvm: no %s: no video mode\n", path); return; }
    int (*ensure)(void) = (int (*)(void))dlsym(RTLD_DEFAULT, "PyGILState_Ensure");
    void (*release)(int) = (void (*)(int))dlsym(RTLD_DEFAULT, "PyGILState_Release");
    int (*run)(const char *) = (int (*)(const char *))dlsym(RTLD_DEFAULT, "PyRun_SimpleString");
    if (!ensure || !release || !run) { fprintf(stderr, "padvm: no Python interpreter in this program\n"); return; }
    snprintf(code, sizeof code,
             "import sys as _s\n"
             "_g = {'__name__': 'padvm_proc', '__file__': '%s'}\n"
             "try:\n"
             "    exec(compile(open(_g['__file__']).read(), _g['__file__'], 'exec'), _g)\n"
             "    _s.modules['padvm_proc'] = type(_s)('padvm_proc'); _s.modules['padvm_proc'].__dict__.update(_g)\n"
             "except Exception:\n"
             "    import traceback; traceback.print_exc()\n",
             path);
    int st = ensure();
    run(code);
    release(st);
}

/* The game is two processes (dp's `multiprocessed`: the screen is drawn by a forked child), and the rules' process
 * never flips the screen. Its run loop sleeps every pass (time.sleep: select() without the interpreter's lock), so
 * select from the main thread of a process whose interpreter is up runs the file there too. */
#include <sys/select.h>
#include <sys/syscall.h>
HOOK int select(int n, fd_set *r, fd_set *w, fd_set *e, struct timeval *t)
{
    static int (*next)(int, fd_set *, fd_set *, fd_set *, struct timeval *);
    static int (*is_up)(void);
    if (!next) next = (int (*)(int, fd_set *, fd_set *, fd_set *, struct timeval *))dlsym(RTLD_NEXT, "select");
    if (!done && syscall(SYS_gettid) == getpid()) {
        if (!is_up) is_up = (int (*)(void))dlsym(RTLD_DEFAULT, "Py_IsInitialized");
        if (is_up && is_up()) run_once();
    }
    return next(n, r, w, e, t);
}

/* a forked child (the screen's process) runs the file for itself, whatever its parent had done */
static void child_again(void) { done = 0; }
__attribute__((constructor)) static void padvm_py_init(void) { pthread_atfork(NULL, NULL, child_again); }
