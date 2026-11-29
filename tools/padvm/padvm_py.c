/* padvm_py.c - a door into a frozen Python game for PAD's video mode runtime (PAD-1677, epic PAD-1654).
 *
 * Dutch Pinball's The Big Lebowski is a PyInstaller build (Python 2.7, pygame on SDL 1.2): its program reads no
 * PYTHONPATH and no sitecustomize, so nothing of ours can be imported the usual way. This object is preloaded into it
 * (the multi-boot `start` script on the machine, run_game.sh in the emulator) and does one thing: the first time a
 * process's main thread sleeps with its interpreter up (select: time.sleep, every pass of the game's loops) it takes
 * the interpreter's lock and runs $PADVM_DIR/padvm_proc.py in the game's own interpreter, once. Everything else - the
 * buttons, the flippers, the ball, the play, the picture, the score - is that Python file's (tools/padvm/padvm_proc.py),
 * through the game's own procgame objects. It never fails the game: no folder, no file, no interpreter = nothing.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define HOOK __attribute__((visibility("default")))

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
#include <pthread.h>
static void child_again(void) { done = 0; }
__attribute__((constructor)) static void padvm_py_init(void) { pthread_atfork(NULL, NULL, child_again); }
