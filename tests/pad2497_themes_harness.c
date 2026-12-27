/* padthemes.h alone (tests/test_pad2497_themes.py): <dir> <state file> <path> [...] prints each path's file or "-" */
#include "../tools/jjp_emu/padthemes.h"
int main(int c, char **v)
{
    printf("%d\n", pth_load(v[1], v[2]));
    for (int i = 3; i < c; i++) { const char *p = pth_map(v[i]); printf("%s\n", p ? strrchr(p, '/') + 1 : "-"); }
    return 0;
}
