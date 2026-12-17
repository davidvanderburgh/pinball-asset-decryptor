/* PAD-2135: tools/jjp_emu/padclips.h on its own - pad2135_clips_harness <mode dir> <path>...: each path's answer, one
 * line each, the sticky window spent between them so every ask is a new play. */
#include <stdio.h>
#define PCL_LOG(...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#include "../tools/jjp_emu/padclips.h"

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    int n = pcl_load(argv[1]);
    printf("slots %d on %d\n", n, pcl_on);
    for (int i = 2; i < argc; i++) {
        const char *a = pcl_map(argv[i]);
        const char *b = pcl_map(argv[i]);                  /* the same play opens it again: the same answer */
        if ((a == NULL) != (b == NULL) || (a && strcmp(a, b))) { printf("unsticky %s\n", argv[i]); return 1; }
        printf("%s\n", a ? strrchr(a, '/') + 1 : "-");
        for (int k = 0; k < pcl_n; k++) pcl_slots[k].last_ms -= 10 * PCL_STICKY_MS;
    }
    return 0;
}
