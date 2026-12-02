"""PAD-1834: a ball running Godzilla's Mecha lane is the "Mecha exit bottom" shot too.

David's Godzilla (2026-12-02): KING CAESAR waited on "Mecha exit bottom" and the lane was run four times - the top
switch (50) then the bottom one (51) 0.2 s later each time - with nothing heard. On the emulator the game sends that
shot for switch 51 alone and only 0x1 for a pass (scripts/proof_pad1834_rig.py). The ports map switch 51 to it as well,
and a shot both a switch line and the game's dispatch send reaches the modes once (shot_once)."""
import pathlib
import re

from tests import test_spike2_mode_roster as R

SDK = pathlib.Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"

MAIN = r"""
#include <stdio.h>
#include <stdint.h>
@FNS@
int main(void)
{
    unsigned long at[64] = { 0 };
    uint64_t both = 0x10000000000ull, bottom = 0x10000000000ull;
    /* the switch line first, the game's dispatch 30 ms later: one; a pass 3 s on: one again; a bit not in both: always */
    printf("%llx ", (unsigned long long)shot_once(bottom, 1000, both, at));
    printf("%llx ", (unsigned long long)shot_once(bottom | 1, 1030, both, at));
    printf("%llx ", (unsigned long long)shot_once(bottom, 4000, both, at));
    printf("%llx ", (unsigned long long)shot_once(0x40, 4010, both, at));
    printf("%llx\n", (unsigned long long)shot_once(0x40, 4020, both, at));
    return 0;
}
"""


def test_a_shot_from_a_switch_line_and_the_dispatch_reaches_the_modes_once(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    fns = "#define SHOT_TWICE_MS 500ul\n" + R._lift(
        src, "static uint64_t shot_once(uint64_t mask, unsigned long now, uint64_t both, unsigned long *at)")
    out = R._host_run(tmp_path, MAIN.replace("@FNS@", fns)).split()
    assert out == ["10000000000", "1", "10000000000", "40", "40"]


def test_the_runtime_drops_the_second_copy_both_ways():
    src = RUNTIME.read_text(encoding="utf-8")
    assert "shot = shot_once(shot, pm_ms(), shot_both, shot_both_at)" in R._lift(src, "static void on_shot(pm_reg *r)")
    assert "shot_once(mask, pm_ms(), shot_both, shot_both_at)" in R._lift(src, "static void switches_deliver(void)\n{")
    assert "shot_both |= sh.mask & port.shot[i].mask" in src and "switch_named |= sh.mask;" in src


def test_the_godzilla_ports_map_the_lanes_bottom_switch_to_its_shot():
    for name in ("godzilla_le-1.16", "godzilla_pro-1.16"):
        text = (SDK / "ports" / (name + ".port")).read_text(encoding="utf-8")
        shot = re.search(r"^shot (0x[0-9a-f]+)\s+Mecha exit bottom\s*$", text, re.M)
        sw = re.search(r"^switch 51\s+(0x[0-9a-f]+) Mecha exit bottom\s*$", text, re.M)
        assert shot and sw and int(shot.group(1), 16) == int(sw.group(1), 16), name
        assert text.index(shot.group(0)) < text.index(sw.group(0)), name   # the shot line first: shot_both, not a new shot
