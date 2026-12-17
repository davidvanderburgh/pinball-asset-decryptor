/* PAD-2157 stand-in: The Big Lebowski's game without its P-ROC board.
 *
 * The stand-in has no P-ROC, and the game gives up without one ("Attempt #10 to initiate the P-ROC failed").  So
 * this is loaded (LD_PRELOAD, for dp's session) into the machine's own game program, start or start.game, byte for
 * byte the update's: as the program starts it logs "game started" and then waits until it is stopped.  The process
 * keeps its own name, so PAD's hold, stop and restart act on it as on the machine.  Every other program is left
 * alone.
 *   gcc -shared -fPIC -O2 -o game.so game.c
 */
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

__attribute__((constructor)) static void standin_game(void)
{
    char exe[512];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0)
        return;
    exe[n] = 0;
    const char *base = strrchr(exe, '/');
    base = base ? base + 1 : exe;
    if (strcmp(base, "start") && strcmp(base, "start.game"))
        return;
    char cwd[512] = "";
    if (!getcwd(cwd, sizeof cwd))
        cwd[0] = 0;
    FILE *f = fopen("/standin/game.log", "a");
    if (f) {
        time_t t = time(NULL);
        char when[32];
        strftime(when, sizeof when, "%H:%M:%S", localtime(&t));
        fprintf(f, "%s game started: %s/%s, pid %d\n", when, cwd, base, (int)getpid());
        fclose(f);
    }
    for (;;)
        pause();
}
