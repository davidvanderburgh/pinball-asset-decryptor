"""PR #104 review: a mode's own challenge the start menu map placed (the Split Flipper Battle, its tournament) and gave
lengths. Its mode must still find its place, and the operator's row Off takes its lengths off the start menu with it.
The runtime's own functions, compiled and run."""
import re
import subprocess

import pytest

from tests.test_start_menu_takeover import CC, _lift, _rt, needs_cc

HEAD = r"""#include <stdio.h>
#include <string.h>
#define CHALLENGE_OWN 16
#define N_CHALLENGE 8
#define N_OWN_CHALLENGE 96
#define FRAME_HOLD_STOCK (-10000)
#define FRAME_PATH_MAX 64
#define pm_snprintf snprintf
struct pm_mode { int x; };
static struct pm_mode me;
static const struct pm_mode *current = &me;
static struct { int (*fn)(unsigned slot); const struct pm_mode *by; char name[40]; int launch; char folder[64]; int stock; } own_challenge[N_OWN_CHALLENGE];
static unsigned char own_placed[N_OWN_CHALLENGE], own_unused[N_OWN_CHALLENGE], own_base[N_OWN_CHALLENGE];
static unsigned char own_version_of[N_OWN_CHALLENGE], own_minutes[96];
static char own_version_words[N_OWN_CHALLENGE][24];
static unsigned short own_rank[N_OWN_CHALLENGE];
static char own_key[N_OWN_CHALLENGE][40];
static int own_pending = -1;
static int (*challenge_fn[N_CHALLENGE])(unsigned slot);
static const struct pm_mode *challenge_by[N_CHALLENGE];
static char challenge_title[N_CHALLENGE][40];
static int challenge_launch[N_CHALLENGE];
static int pm_challenge_menu(void) { return 1; }
static int site(const char *n) { (void)n; return 0; }
static long pm_port_value(const char *k, long d) { (void)k; return d; }
static int pm_message_restore(unsigned id) { (void)id; return 0; }
static const char *pm_challenge_name(unsigned s) { (void)s; return ""; }
static void say(const char *f, ...) { (void)f; }
static int msel_take(unsigned s) { (void)s; return 0; }
static int on_pick(unsigned s) { (void)s; return 1; }
static long number(const char **p, int *ok)
{
    long v = 0;
    *ok = **p >= '0' && **p <= '9';
    while (**p >= '0' && **p <= '9') v = v * 10 + (*(*p)++ - '0');
    return v;
}
"""

LIFTED = ("static int str_eq(", "static void str_copy(", "static void challenge_words(", "int pm_challenge_add(",
          "int pm_challenge_version(", "void pm_challenge_release(", "static int tim_minutes(", "static int tim_slot(",
          "static void tim_lengths(", "static void tim_entry(", "static void msel_place(")

MAIN = r"""
static void show(const char *what)
{
    int k;
    printf("%s:", what);
    for (k = 0; k < N_OWN_CHALLENGE; k++)
        if (own_challenge[k].fn)
            printf(" [%s/%s %s]", own_challenge[k].folder, own_challenge[k].name,
                   own_challenge[k].stock ? "not set up" : own_challenge[k].fn == on_pick ? "plays" : "?");
    printf("\n");
}
int main(int argc, char **argv)
{
    int slot = -1, again, early = argc > 1 && argv[1][0] == 'e';
    const char *shown = argc > 2 ? argv[2] : "";
    char place[90], etime[90];
    snprintf(place, sizeof place, "FIGHTS|BATTLE TOURNAMENT%s%s", *shown ? "|" : "", shown);
    snprintf(etime, sizeof etime, "FIGHTS|%s|10,5", *shown ? shown : "BATTLE TOURNAMENT");
    if (early) slot = pm_challenge_add("BATTLE TOURNAMENT", on_pick);
    msel_place(place);
    tim_entry(etime);
    if (!early) slot = pm_challenge_add("BATTLE TOURNAMENT", on_pick);
    show("on");
    pm_challenge_release((unsigned)slot);
    show("off");
    again = pm_challenge_add("BATTLE TOURNAMENT", on_pick);
    show("on again");
    printf("same slot: %d\n", again == slot);
    return 0;
}
"""


@needs_cc
@pytest.mark.parametrize("when", ["early", "late"])         # the mode adds it before / after the map's file is read
@pytest.mark.parametrize("shown", ["", "BIG FIGHT"])        # the map's own name for it
def test_a_placed_entry_with_lengths_comes_and_goes_whole(tmp_path, when, shown):
    src = re.sub(r"/\*.*?\*/", "", _rt(), flags=re.S)           # (a ';' in a comment stops _lift)
    key = "static const char *own_key_of(int k) { return own_key[k][0] ? own_key[k] : own_challenge[k].name; }\n"
    assert key in src
    parts = [_lift(src, s) for s in LIFTED]
    (tmp_path / "t.c").write_text(HEAD + parts[0] + "\n" + key + "\n".join(parts[1:]) + MAIN)
    subprocess.check_call([CC, "-O0", "-w", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")])
    out = subprocess.check_output([str(tmp_path / "t"), when, shown], text=True).splitlines()
    at = "FIGHTS/%s" % (shown or "BATTLE TOURNAMENT")
    both = " [%s/10 MINUTES plays] [%s/5 MINUTES plays]" % (at, at)
    assert out == ["on:" + both, "off:", "on again:" + both, "same slot: 1"]


@needs_cc
def test_a_step_of_an_entry_left_in_not_used_is_off_every_menu(tmp_path):
    """The battle left in Not used takes the tournament that is still its step with it, lengths too; one placed on the
    map (no step of it) stays, and so does the step of an entry that is on the menu."""
    src = re.sub(r"/\*.*?\*/", "", _rt(), flags=re.S)
    fns = [next(ln for ln in src.splitlines() if ln.startswith("static int %s(int k)" % n))
           for n in ("frame_ver_root", "frame_is_version", "frame_base_unused")]
    (tmp_path / "v.c").write_text(
        "#include <stdio.h>\nstatic unsigned char own_unused[8], own_base[8], own_version_of[8];\n" + "\n".join(fns) + """
int main(void)
{
    int u;
    own_version_of[1] = 0 + 1;                  /* 1: a step of 0 */
    own_base[2] = 1 + 1;                        /* 2: a length of that step */
    for (u = 0; u < 2; u++) {                   /* 3: placed, no step of anything */
        own_unused[0] = u;
        printf("%d%d%d%d\\n", frame_base_unused(0), frame_base_unused(1), frame_base_unused(2), frame_base_unused(3));
    }
    return 0;
}
""")
    subprocess.check_call([CC, "-O0", "-w", "-o", str(tmp_path / "v"), str(tmp_path / "v.c")])
    assert subprocess.check_output([str(tmp_path / "v")], text=True).split() == ["0000", "0110"]
    assert "&& !frame_base_unused(k)" in src[src.index("static void challenge_menu_frame("):][:12000]
