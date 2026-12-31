"""PAD-2791: a wrapped call changes ONE word of the game. Its ball save process waits by jumping to the word after the
call pad_mode_runtime.c wraps there; the old two-word hook had put an address in it, and the game ran the address."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_spike2_mode_roster import _host_run, _lift

SDK = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk"
RT = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
CALL = "static unsigned hook_call(unsigned addr, void *wrapper)\n{"
PARTS = ["static int near_segment(unsigned long base, unsigned long addr, struct near_code *c)\n{",
         "static int near_room(unsigned long addr)\n{", "static unsigned near_bl(unsigned long addr, unsigned long to)\n{"]
STATE = ("#define NEAR_REACH 0x1fffff0ul\n#define NEAR_PLENTY 48\n#define MAP_R 1u\n#define MAP_X 2u\n#define MAP_GAME 4u\n"
         "static unsigned *near_slots;\nstatic int near_used, near_n;\n"
         "struct near_code { unsigned long lo, end, next; };\n"
         "static struct { unsigned long lo, hi; unsigned how; } maps[4];\nstatic int n_maps;\n")


def test_the_call_is_the_only_word_it_writes():
    assert "#define NEAR_PLENTY 48 " in RT and "#define NEAR_REACH 0x1fffff0ul" in RT and "struct near_code { unsigned long lo, end, next; };" in RT
    body = _lift(RT, CALL)
    assert re.findall(r"\bp\[(\d)\] = ", body) == ["0"] and "p[1]" not in body


def _room(tmp_path, end, next_at, kernel):
    """near_room() over a program whose code ends at `end` and whose data starts at `next_at`; `kernel(want)` is mmap."""
    code = ("#include <stdio.h>\n#include <string.h>\n" + STATE
            + "static void say(const char *f, ...) { (void)f; }\nstatic int freed, prot;\n"
              "static void *mmap(void *w, unsigned long n, int p, int f, int fd, long o)\n"
              "{ unsigned long want = (unsigned long)w; (void)n; (void)p; (void)f; (void)fd; (void)o; return (void *)(" + kernel + "); }\n"
              "static int munmap(void *a, unsigned long n) { (void)a; (void)n; freed++; return 0; }\n"
              "static int mprotect(void *a, unsigned long n, int p) { (void)a; (void)n; (void)p; prot++; return 0; }\n"
            + "\n".join(_lift(RT, p) for p in PARTS) +
            "\nint main(void)\n{\n    static unsigned e[1024];\n    unsigned *h = e + 13;\n"
            "    e[0] = 0x464c457f; ((unsigned char *)e)[4] = 1; e[7] = 52; ((unsigned short *)e)[22] = 3;\n"
            "    h[0] = 0x70000001; h[2] = 0x500000; h[5] = 8;\n"                       # .ARM.exidx: not a segment of its own
            "    h[8] = 1; h[10] = 0x8000; h[13] = %#xu - 0x8000u;\n"
            "    h[16] = 1; h[18] = %#xu; h[21] = 0x1000;\n"
            "    maps[0].lo = (unsigned long)e; maps[0].hi = maps[0].lo + 4096; maps[0].how = 7; n_maps = 1;\n"
            "    printf(\"%%d \", near_room(0x3ced18));\n"
            "    printf(\"%%lx %%d %%d %%d\\n\", (unsigned long)near_slots, near_n, freed, prot);\n    return 0;\n}\n" % (end, next_at))
    return _host_run(tmp_path, code).split()


def test_the_slots_go_after_the_codes_last_byte(tmp_path):
    """Godzilla Pro 1.17, and a program with no page between its code and its data (James Bond LE 1.06)."""
    assert _room(tmp_path, 0x6CF3A8, 0x6D7100, "-1") == ["1", "6cf3a8", "395", "0", "1"]
    assert _room(tmp_path, 0x73A5B4, 0x73B000, "-1") == ["1", "73a5b8", "329", "0", "1"]


def test_a_program_that_fills_its_last_page_gets_the_page_before_its_data(tmp_path):
    """Stranger Things LE 1.12 has 28 bytes left. A page the kernel puts elsewhere is given back, and the next tried."""
    assert _room(tmp_path, 0x6CFFE4, 0x6D7100, "want") == ["1", "6d0000", "512", "0", "0"]
    assert _room(tmp_path, 0x6CFFE4, 0x6D7100, "want == 0x6d0000 ? 0x76500000 : want") == ["1", "6d1000", "512", "1", "0"]
    assert _room(tmp_path, 0x6CFFE4, 0x6D7100, "-1") == ["1", "6cffe8", "3", "0", "1"]
    assert _room(tmp_path, 0x73B000, 0x73B000, "-1")[:1] == ["0"]              # none at all: refused, not misplaced


def test_the_branch_lands_on_its_slot_and_never_out_of_reach(tmp_path):
    code = ("#include <stdio.h>\n" + STATE + _lift(RT, PARTS[2]) +
            "\nint main(void) { printf(\"%x %x %x %x\\n\", near_bl(0x3ced18, 0x6d0000), near_bl(0x6d0000, 0x3ced18),"
            " near_bl(0x3ced18, 0xb3f00000), near_bl(0x3ced18, 0x3ced18 + 8 + 0x2000000)); return 0; }\n")
    out = [int(x, 16) for x in _host_run(tmp_path, code).split()]
    for at, to, w in ((0x3CED18, 0x6D0000, out[0]), (0x6D0000, 0x3CED18, out[1])):
        off = (w & 0xFFFFFF) - (0x1000000 if w & 0x800000 else 0)
        assert w >> 24 == 0xEB and at + 8 + 4 * off == to
    assert out[2:] == [0, 0]


ARM_MAIN = r'''
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
%s
static void say(const char *f, ...) { (void)f; }
%s
/* the game's own shape: the call, then the word it jumps back to after each sleep, which loads its clock again */
extern unsigned process(unsigned *clock, unsigned turns);
extern unsigned site[];
__asm__(".arm\n.text\n.globl process\n.type process,%%function\nprocess:\n push {r4,r5,r6,lr}\n sub sp, sp, #8\n"
        " str r0, [sp, #4]\n mov r4, r1\n mov r5, #0\n mov r0, #5\n.globl site\nsite:\n bl serve\n"
        "1: ldr r3, [sp, #4]\n ldr r6, [r3]\n add r5, r5, r6\n subs r4, r4, #1\n beq 2f\n bl nap\n cmp r3, #1\n b 1b\n"
        "nap: mov r3, #0\n bx lr\n2: mov r0, r5\n add sp, sp, #8\n pop {r4,r5,r6,pc}\n");
static int served, wrapped;
unsigned serve(unsigned a) { served += (int)a; return 0; }
static unsigned (*game)(unsigned);
static unsigned wrap(unsigned a) { wrapped++; return game(a + 1); }
int main(void)
{
    unsigned clock = 7, was = site[1];
    maps[0].lo = 0x10000; maps[0].hi = 0x11000; maps[0].how = 7; n_maps = 1;
    game = (unsigned (*)(unsigned))hook_call((unsigned)site, (void *)wrap);
    printf("%%d %%d ", game == serve, site[1] == was);
    printf("%%u ", process(&clock, 1000));
    printf("%%d %%d\n", served, wrapped);
    return 0;
}
'''


def test_a_loop_back_to_the_word_after_the_call_runs_as_the_game_wrote_it(tmp_path):
    cc, qemu = shutil.which("arm-linux-gnueabihf-gcc"), shutil.which("qemu-arm-static") or shutil.which("qemu-arm")
    if not cc or not qemu:
        pytest.skip("no ARM compiler and emulator here")
    lifted = "\n".join(_lift(RT, p) for p in ["static unsigned bl_target(unsigned addr, unsigned w)\n{"] + PARTS + [CALL])
    src, exe = tmp_path / "loop.c", tmp_path / "game"
    src.write_text(ARM_MAIN % (STATE, lifted), encoding="utf-8")
    r = subprocess.run([cc, "-marm", "-O1", "-static", "-no-pie", "-fno-pie", "-o", str(exe), str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([qemu, str(exe)], capture_output=True, text=True, timeout=60)
    assert (out.returncode, out.stdout.split()) == (0, ["1", "1", "7000", "6", "1"]), out.stderr
