/* PAD-2134: tools/jjp_emu/padsounds.h on its own - pad2134_sounds_harness <mode dir>, then one command a line on
 * stdin, one answer a line on stdout:
 *     key <path>          the key the game's sound at <path> is (or -)
 *     pick <key> <m>      what one play of <key> plays in music mode <m>: a file name, or - (the game's own)
 *     sample <key> <p>    the game loaded <key> as sample <p> (a number); then "of <p>" answers its key
 *     of <p>              the key whose sample (or data) is <p>
 *     start               a game starts (the jukebox's history clears)
 *     attract <ms>        the attract sound at <ms>, or -
 *     gain <db>           a LOUDNESS row's gain
 *     names               the music modes' names, |-joined
 *     sticky <key> <m>    a stream's pick: the same within PS_STICKY_MS
 *     together <key> <m>  a voice's pick: the same within PS_TOGETHER_MS
 *     drop <p>            the game dropped sample <p>
 *     stem <key>          the key's name without its folder or extension */
#include <stdint.h>
#include <stdio.h>
#define PS_LOG(...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#include "../tools/jjp_emu/padsounds.h"

static int key_of(const char *k)
{
    for (int i = 0; i < ps_nkeys; i++) if (!strcasecmp(ps_keys[i].key, k)) return i;
    return -1;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    int used = ps_load(argv[1]);
    printf("used %d on %d modes %d\n", used, ps_on, ps_nmodes);
    char line[1024], a[512];
    long v;
    int m;
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        if (sscanf(line, "key %511s", a) == 1) {
            int k = ps_key_of_path(a);
            printf("%s\n", k >= 0 ? ps_keys[k].key : "-");
        } else if (sscanf(line, "pick %511s %ld", a, &v) == 2) {
            int f = ps_pick(key_of(a), (int)v);
            printf("%s\n", f >= 0 ? ps_files[f].name : "-");
        } else if (sscanf(line, "sample %511s %ld", a, &v) == 2) {
            ps_note_sample(key_of(a), (void *)(uintptr_t)v, (void *)(uintptr_t)(v + 1000));
            printf("ok\n");
        } else if (sscanf(line, "plays %ld %511s %d", &v, a, &m) == 3) {      /* PAD-2639: voice, key, music mode */
            ps_played((void *)(uintptr_t)v, ps_pick(key_of(a), m), m);
            printf("ok\n");
        } else if (sscanf(line, "own %ld", &v) == 1) {
            ps_played((void *)(uintptr_t)v, -1, 1);
            printf("ok\n");
        } else if (sscanf(line, "on %ld", &v) == 1) {
            m = 0;
            const char *f = ps_playing((void *)(uintptr_t)v, &m);
            printf("%s %d\n", f ? f : "-", m);
        } else if (sscanf(line, "of %ld", &v) == 1) {
            void *smp = NULL;
            int k = ps_key_of_data((void *)(uintptr_t)v, &smp);
            printf("%s %ld\n", k >= 0 ? ps_keys[k].key : "-", (long)(uintptr_t)smp);
        } else if (!strcmp(line, "start")) {
            ps_game_start();
            printf("ok\n");
        } else if (sscanf(line, "attract %ld", &v) == 1) {
            int f = ps_attract_next(v);
            printf("%s\n", f >= 0 ? ps_files[f].name : "-");
        } else if (sscanf(line, "gain %ld", &v) == 1) {
            printf("%.4f\n", ps_db_gain((int)v));
        } else if (!strcmp(line, "names")) {
            for (int m = 0; m < ps_nmodes; m++) printf("%s%s", m ? "|" : "", ps_names[m]);
            printf("\n");
        } else if (sscanf(line, "sticky %511s %ld", a, &v) == 2) {
            int f = ps_pick_sticky(key_of(a), (int)v);
            printf("%s\n", f >= 0 ? ps_files[f].name : "-");
        } else if (sscanf(line, "together %511s %ld", a, &v) == 2) {
            int f = ps_pick_within(key_of(a), (int)v, PS_TOGETHER_MS);
            printf("%s\n", f >= 0 ? ps_files[f].name : "-");
        } else if (sscanf(line, "drop %ld", &v) == 1) {
            ps_drop_sample((void *)(uintptr_t)v);
            printf("ok\n");
        } else if (sscanf(line, "stem %511s", a) == 1) {
            char st[160];
            int k = key_of(a);
            if (k >= 0) ps_stem(k, st, sizeof st); else snprintf(st, sizeof st, "-");
            printf("%s\n", st);
        } else printf("?\n");
        fflush(stdout);
    }
    return 0;
}
