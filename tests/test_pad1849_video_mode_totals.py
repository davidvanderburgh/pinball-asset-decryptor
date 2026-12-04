"""PAD-1849: every maker's video mode runtime keeps the play's last frame up for 3 s with "TOTAL" and the points it
paid (Stern's runtime has had it since PAD-1835).

The shared part is vm_total.h (the pixel font, the commas, the fade, the 128 x 32 dots band): compiled here natively
and checked dot by dot. The rest checks each runtime holds its end for the total and that the shipped builds carry it.
"""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENG = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, ENG)


def _read(*p):
    with open(os.path.join(*p), encoding="utf-8") as f:
        return f.read()


def _engine_build():
    """The engine's build.py, loaded by its path: tools/padvm has a build.py too, and a bare "import build" takes
    whichever another test on the same worker put first on sys.path (PAD-1895)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("vm_engine_build_1849", os.path.join(ENG, "build.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "vm_total.h"
static uint8_t px[VMT_DW * VMT_DH * 3];
int main(void)
{
    long long ns[] = { 0, 7, 999, 1000, 1234567, -45000, 9223372036854775807LL };
    char b[40];
    unsigned i;
    int x, y;
    for (i = 0; i < sizeof ns / sizeof ns[0]; i++) { vmt_points(ns[i], b, sizeof b); printf("P %s\n", b); }
    printf("A %d %d %d %d\n", vmt_alpha256(0), vmt_alpha256(125), vmt_alpha256(250), vmt_alpha256(3000));
    printf("W %d\n", vmt_width("TOTAL"));
    memset(px, 0, sizeof px);                         /* mono, on black: the dots as # (lit) and . */
    vmt_dots(px, 1234567, 256, 1, 0xff6000u);
    for (y = 0; y < VMT_DH; y++) {
        printf("M ");
        for (x = 0; x < VMT_DW; x++) {
            uint8_t *o = px + (y * VMT_DW + x) * 3;
            putchar(o[0] == 0xff && o[1] == 0x60 ? '#' : o[0] || o[1] || o[2] ? '+' : '.');
        }
        putchar('\n');
    }
    memset(px, 0xff, sizeof px);                      /* colour, on white: the band darkens what it covers */
    vmt_dots(px, 5, 256, 0, 0);
    printf("C %d %d %d %d\n", px[0], px[(2 * VMT_DW) * 3], px[(20 * VMT_DW + 2) * 3], px[(31 * VMT_DW) * 3]);
    memset(px, 0xff, sizeof px);                      /* half faded in: the band half as dark */
    vmt_dots(px, 5, 128, 0, 0);
    printf("H %d\n", px[(20 * VMT_DW + 2) * 3]);
    return 0;
}
"""


@pytest.fixture(scope="module")
def harness_out(tmp_path_factory):
    EB = _engine_build()
    cc = EB.native_cc()
    if not cc:
        pytest.skip("needs a C compiler (cc, gcc, clang or zig)")
    d = tmp_path_factory.mktemp("vmt")
    src = d / "t.c"
    src.write_text(HARNESS)
    exe = str(d / ("t.exe" if os.name == "nt" else "t"))
    subprocess.run(cc + ["-std=gnu11", "-O2", "-Wall", "-Werror", "-I", ENG, "-o", exe, str(src)], check=True,
                   capture_output=True)
    return subprocess.run([exe], check=True, capture_output=True, text=True).stdout.splitlines()


def test_points_have_a_comma_every_three_digits(harness_out):
    assert [l[2:] for l in harness_out if l.startswith("P ")] == [
        "0", "7", "999", "1,000", "1,234,567", "-45,000", "9,223,372,036,854,775,807"]


def test_the_band_fades_in_over_a_quarter_second(harness_out):
    assert "A 0 128 256 256" in harness_out


def test_dots_band_words_and_points(harness_out):
    rows = [l[2:] for l in harness_out if l.startswith("M ")]
    assert len(rows) == 32 and all(len(r) == 128 for r in rows)
    assert rows[0] == rows[1] == rows[30] == rows[31] == "." * 128          # the game's dots above and below
    for y in (2, 29):                                                         # the band's edges: dimmer mono dots
        assert rows[y] == "+" * 128
    total = [r for r in rows[5:12]]                                           # "TOTAL" at one dot a font px
    lit = [x for r in total for x, c in enumerate(r) if c == "#"]
    w = int([l for l in harness_out if l.startswith("W ")][0][2:])
    assert min(lit) == (128 - w) // 2 and max(lit) == (128 - w) // 2 + w - 1
    assert all("#" not in r for r in rows[3:5] + rows[12:13])
    pts = [x for r in rows[13:27] for x, c in enumerate(r) if c == "#"]       # 1,234,567 at two dots a font px
    assert pts and abs((128 - 1 - max(pts)) - min(pts)) <= 4                  # centred (a 1's blank left columns)
    assert "#" in rows[13] and "#" in rows[26] and all("#" not in r for r in rows[27:29])


def test_colour_band_on_sixteen_levels(harness_out):
    c = [int(v) for v in [l for l in harness_out if l.startswith("C ")][0][2:].split()]
    assert c[0] == 255 and c[3] == 255                                        # outside the band: untouched
    assert c[1] == 0xff                                                       # the yellow edge's red
    assert c[2] % 17 == 0 and c[2] < 80                                       # 78% dark, on the panel's levels
    h = int([l for l in harness_out if l.startswith("H ")][0][2:])
    assert c[2] < h < 255 and h % 17 == 0


# ------------------------------------------------------------------------------------------- each runtime
def test_libpadvm_draws_the_total_and_ships_it():
    src = _read(ENG, "vm_host.c")
    assert "PVM_API void pvm_total(int32_t on, long long points, int32_t a256)" in src
    assert "if (pvm_tot_on) draw_total(" in src
    with open(os.path.join(ENG, "prebuilt", "libpadvm.so"), "rb") as f:
        assert b"pvm_total" in f.read()
    EB = _engine_build()
    with open(os.path.join(ENG, "prebuilt", "libpadvm.so.sha")) as f:
        assert f.read().strip() == EB.host_hash()                             # vm_total.h is in its hash


def test_jjp_holds_its_last_frame_with_the_total():
    src = _read(TOOLS, "jjp_emu", "jjp_vmode.c")
    assert "#define VMJ_TOTAL_MS 3000" in src and "vm_draw_total(" in src
    assert "its total, %lld points, stays on its last frame" in src


def test_cgc_and_spike1_put_the_total_on_their_dots():
    cgc = _read(ROOT, "pinball_decryptor", "plugins", "cgc", "vm_cgc_runtime.h")
    assert "vmt_dots(vmc_dots" in cgc and 'vmc_end("CGC\'s menu came up", vmc_tot_at != 0)' in cgc
    from pinball_decryptor.plugins.cgc import video_modes as CV
    assert "vm_total.h" in CV.ENGINE_FILES and '#include "include/vm_total.h"' in CV.SOURCE
    s1 = _read(TOOLS, "padvm", "s1", "padvm_s1.c")
    assert '#include "vm_total.h"' in s1 and "vmt_dots(dots, tot_pts" in s1


def test_pinball_brothers_holds_and_pays_an_end_during_the_total():
    play = _read(TOOLS, "padvm", "padvm_play.h")
    assert "static void play_total(long pts)" in play and "pvm_total(1, P.tot_pts, a)" in play
    pb = _read(TOOLS, "padvm", "padvm_pbio.c")
    assert "volatile int32_t over;" in pb and "S->over = 1; play_total(play_pay());" in pb
    assert "(!from_outside || S->over) && S->outcome >= 0" in pb
    sys.path.insert(0, os.path.join(TOOLS, "padvm"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("padvm_build_1849", os.path.join(TOOLS, "padvm", "build.py"))
    B = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(B)
    for name in ("fast", "pbio"):
        assert os.path.join(ENG, "vm_total.h") in [os.path.normpath(p) for p in B.sources(name)]
        with open(os.path.join(TOOLS, "padvm", "padvm_%s.so.sha" % name)) as f:
            assert f.read().strip() == B.source_hash(name), name


def test_spooky_runtimes_hold_for_the_total():
    gd = _read(TOOLS, "spooky_emu", "modes", "godot", "pad_video.gd")
    assert "const TOTAL_MS := 3000" in gd and "_total(start_paid + paid, word)" in gd and 'commas(paid)' in gd
    pr = _read(TOOLS, "spooky_emu", "modes", "proc", "padvideo_proc.py")
    assert "TOTAL_MS = 3000" in pr and "L.pvm_total(1, self.tot_pts, a)" in pr and "self.start_paid + paid" in pr
    cs = _read(TOOLS, "spooky_emu", "modes", "unity", "PadVideo.cs")
    assert 'dlsym(h, "pvm_total")' in cs and "pTotal(1, totPts, a)" in cs and "totPts = startPaid + paid" in cs
    needle = "pvm_total".encode("utf-16-le")
    for d in ("scooby_doo", "beetlejuice", "evil_dead", "halloween_78", "ultraman", "texas_chainsaw"):
        with open(os.path.join(TOOLS, "spooky_emu", "modes", "unity", "prebuilt", d, "PadModes.dll"), "rb") as f:
            assert needle in f.read(), d

