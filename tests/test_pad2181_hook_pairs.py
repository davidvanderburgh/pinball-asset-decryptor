"""PAD-2181: a gate of two hooks in the mode runtime is both hooks or neither, and both machines' runtime objects
link everything they call.

Four gates need two sites to work: the Insider Connected gate (agent_header + agent_begin), the score feed (the event
bus + the tick), a full-screen clip's frame hand-over (frame_end + frame_kick) and the backdrop (backdrop_draw +
scene_show). Each hooked the first site and then tried the second; when the second could not be hooked the first
stayed hooked, while the Insider gate's log said NOTHING IS HOOKED. Now the first site's words are taken before it is
hooked (site_keep) and written back when the second fails (site_put_back).

- the helpers and frame_arm, lifted verbatim and run on the host with a hook that writes a jump like the real one and
  fails when told: the second failing leaves the first site's own words; both working leaves both hooked
- every one of the four gates keeps the first site's words before hooking it and puts them back on the failure path
- prc_readable (PAD-2078) is defined where both layers build it: the 64-bit object called it unresolved, and
  build_mode.sh now refuses a runtime function the object leaves undefined
"""
import pathlib
import re

from tests.test_spike2_mode_roster import _host_run, _lift

REPO = pathlib.Path(__file__).resolve().parents[1]
SDK = REPO / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"


def _src():
    return RUNTIME.read_text(encoding="utf-8")


_HOST = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#define PM_CAN_CLIPS 0x0008u
typedef void hook_fn_t(unsigned *);
static unsigned *page;                         /* two sites, 16 bytes apart */
static int hooks_left = 99, hooks_tried;
static unsigned tramp_word = 0x12345678u;
static pm_addr fn(const char *n) { return (pm_addr)(unsigned long)(page + (strcmp(n, "frame_end") ? 4 : 0)); }
static void *site(const char *n) { return (void *)1; }
static int hook(pm_addr addr, void (*logger)(pm_reg *))
{
    unsigned *p = (unsigned *)(unsigned long)addr;
    hooks_tried++;
    if (hooks_left-- <= 0) return 0;
    p[1] = tramp_word; p[0] = 0xe51ff004u;     /* ldr pc, [pc, #-4] and the trampoline's address */
    return 1;
}
static long pm_port_value(const char *n, long d) { return d; }
static void say(const char *f, ...) { }
static unsigned can = PM_CAN_CLIPS;
static int clip_v2, clip_layer, frame_hooked, frame_draws;
static void on_frame_end(pm_reg *r) { }
static void on_frame_kick(pm_reg *r) { }
"""

_MAIN = r"""
int main(int argc, char **argv)
{
    int i;
    unsigned want[8] = { 0xe92d40f8u, 0xe2505000u, 0, 0, 0xe590c004u, 0xe1a00001u, 0, 0 };
    page = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);   /* pm_addr is 32-bit */
    for (i = 0; i < 8; i++) page[i] = want[i];
    hooks_left = argc > 1 ? argv[1][0] - '0' : 99;
    frame_arm();
    printf("tried=%d hooked=%d end=%08x,%08x kick=%08x,%08x\n", hooks_tried, frame_hooked, page[0], page[1],
           page[4], page[5]);
    return 0;
}
"""


def _harness(tmp_path, arg):
    src = _src()
    m = re.search(r"struct site_words \{[^}]*\};", src)
    code = "\n".join([_HOST, m.group(0), _lift(src, "static struct site_words site_keep("),
                      _lift(src, "static void site_put_back("), _lift(src, "static void frame_arm(void)"), _MAIN])
    return _host_run(tmp_path, code, args=(arg,)).strip()


def test_the_second_hook_failing_gives_the_first_site_its_words_back(tmp_path):
    # one hook works, the second is refused: before PAD-2181 frame_end stayed `ldr pc, [pc, #-4]; <trampoline>`
    assert _harness(tmp_path, "1") == "tried=2 hooked=0 end=e92d40f8,e2505000 kick=e590c004,e1a00001"


def test_both_hooks_working_leave_both_hooked(tmp_path):
    assert _harness(tmp_path, "9") == "tried=2 hooked=1 end=e51ff004,12345678 kick=e51ff004,12345678"


def test_the_first_hook_failing_tries_no_second(tmp_path):
    assert _harness(tmp_path, "0") == "tried=1 hooked=0 end=e92d40f8,e2505000 kick=e590c004,e1a00001"


_GATES = {
    "static void frame_arm(void)": ('fn("frame_end")', 'hook(fn("frame_kick")'),
    "static void backdrop_arm(void)": ('fn("backdrop_draw")', 'hook(fn("scene_show")'),
    "static void feed_arm(void)": ("bus->addr", 'hook(fn("tick")'),
    "static int insider_arm(void)": ('fn("agent_header")', 'hook_veto(fn("agent_begin")'),
}


def test_every_two_site_gate_keeps_and_puts_back_the_first_site():
    src = _src()
    for signature, (first, second) in _GATES.items():
        body = _lift(src, signature)
        keep = body.index("struct site_words kept = site_keep(%s);" % first)
        assert keep < body.index("hook(%s," % first), signature
        # the second hook's failure path writes the first site back before it gives up
        tail = body[body.index(second):]
        assert tail.index("site_put_back(&kept);") < tail.index("return"), signature


def test_no_other_gate_joins_two_hooks_in_one_condition():
    src = re.sub(r"/\*.*?\*/", " ", _src(), flags=re.S)
    joined = list(re.finditer(r"if \(!?hook\w*\([^;{]*(?:&&|\|\|)\s*!?hook\w*\([^{]*\{\s*(\w+)", src))
    # the two `||` gates left (score feed, Insider) put the first site back first thing in the failure branch
    assert len(joined) == 2, [m.group(0) for m in joined]
    assert [m.group(1) for m in joined] == ["site_put_back", "site_put_back"]


def test_prc_readable_is_built_by_both_layers():
    src = _src()
    i = src.index("static int prc_readable(unsigned long a, unsigned long n)\n{")
    # no #if opened before it is still open there: count the runtime's conditionals up to the definition
    stack = []
    for line in src[:i].splitlines():
        s = line.strip()
        if s.startswith("#if"):
            stack.append(s)
        elif s.startswith("#endif"):
            stack.pop()
    assert stack == [], stack
    assert "static int prc_readable(unsigned long a, unsigned long n);" not in src


def test_build_mode_refuses_a_runtime_function_left_undefined():
    text = (SDK / "build_mode.sh").read_text(encoding="utf-8")
    assert 'grep -qE "^static [^=;(]*[ *]${sym}\\(" "$RUNTIME"' in text
    assert 'missing="$missing $sym"' in text
