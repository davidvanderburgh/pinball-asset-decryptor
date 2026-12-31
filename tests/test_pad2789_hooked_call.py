"""PAD-2789: a hooked call leaves the word after it alone when the game branches to that word (every Spike 2 game's ball
save process does, at `ball_save_serve`). The hook is lifted verbatim and run on made-up game words."""
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_pad2691_drop_targets as T91  # noqa: E402

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#define MAP_R 1u
#define TRAMP_WORDS 64
static unsigned tramp[TRAMP_WORDS];
static int tramp_used, room = 1;
static int maps_has(unsigned long a, unsigned long n, unsigned how) { (void)how; return a >= 0x300000 && a + n <= 0x310000; }
static unsigned near_words(unsigned addr) { (void)addr; return room ? 0x30fff0u : 0; }
%s
#define AT(a) (*(unsigned *)(unsigned long)(a))
#define CALL 0x308000u
static void game(unsigned branch_at, unsigned branch)
{
    unsigned a;
    tramp_used = 0;
    for (a = 0x300000; a < 0x310000; a += 4) AT(a) = 0xe3a00006u;       /* mov r0, #6 */
    AT(CALL) = 0xebfff5f6u;                                             /* bl */
    AT(CALL + 4) = 0xe59d3008u;                                         /* ldr r3, [sp, #8] */
    if (branch_at) AT(branch_at) = branch;
}
static void show(const char *what)
{
    unsigned to = hook_call(CALL, (void *)0x1234), w = AT(CALL), n = CALL + 8 + ((w & 0xffffffu) << 2);
    printf("%%s: %%s, first %%s, second %%s, thunk %%s\n", what, to == CALL + 8 - 0x2828 ? "hooked" : to ? "wrong target" : "refused",
           w == 0xebfff5f6u ? "as it was" : w == 0xe51ff004u ? "jump" : (w >> 24) == 0xeb && n == 0x30fff0u ? "call near" : "?",
           AT(CALL + 4) == 0xe59d3008u ? "as it was" : "ours",
           tramp_used && tramp[2] == 0xe59d3008u && tramp[4] == CALL + 8
           && (w != 0xebfff5f6u && w != 0xe51ff004u ? AT(n) == 0xe51ff004u && AT(n + 4) == (unsigned)(unsigned long)tramp : 1) ? "ok" : "none");
}
int main(void)
{
    if (mmap((void *)0x300000, 0x10000, 3, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) == MAP_FAILED) return 2;
    game(0, 0); show("no branch");
    game(CALL + 0x11c, 0xeaffffb8u); show("b from after");              /* 4376c4: b 4375ac, Stranger Things LE 1.13 */
    game(CALL - 0x100, 0x0a00003fu); show("beq from before");
    game(CALL + 0x11c, 0xeaffffb7u); show("b to the call");
    game(CALL + 0x11c, 0xebffffb8u); show("bl");
    room = 0; game(CALL + 0x11c, 0xeaffffb8u); show("no room");
    return 0;
}
"""


def _lifted():
    src = T91._src("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    a = src.index("static int branch_lands(")
    b = src.index("/* Two free words a `bl` at addr reaches")
    c = src.index("static unsigned hook_call(unsigned addr, void *wrapper)")
    return src[a:b] + src[c:src.index("\n}\n", c) + 3]


@T91.needs_gcc
def test_the_word_the_game_branches_to_stays(tmp_path):
    out = T91._c(tmp_path, HARNESS % _lifted())
    two = "hooked, first jump, second ours, thunk ok"
    one = "hooked, first call near, second as it was, thunk ok"
    assert out == [
        "no branch: " + two, "b from after: " + one, "beq from before: " + one, "b to the call: " + two, "bl: " + two,
        "no room: refused, first as it was, second as it was, thunk none"]
