"""PAD-2790: the Spike 3 boot menu was black on a real machine.

Every Spike 3 kernel is given one EDID file for the backbox LCD that lists all
four panels Stern fits, 1360x768 first and preferred. The menu took the
preferred mode; the machine's panel is two bits of the cabinet-input chain,
which is where the game and the boot splash read it. The menu could also open
the display while the splash still held it, and then never showed at all.

egl_kms.c and stubs_s3.c are aarch64 machine code, but plain Linux C: built
natively here, with the kernel's answers made up by the harness.
"""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "tools")
SEL = os.path.join(ROOT, "spike2_emu", "codeselect")
S3KMS = os.path.join(ROOT, "spike3_emu", "s3kms.c")

HARNESS = r"""
#define _GNU_SOURCE
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stubs_s3.c"
#undef _GNU_SOURCE
#include "egl_kms.c"

static int byte1 = 0xff, spi_dead, busy, master_errno, asked;
static long long slept;
void sel_log(const char *f, ...) { (void)f; }
void sel_sleep_ms(long ms) { slept += ms; }
int ioctl(int fd, unsigned long q, ...)
{
    va_list a; void *p;
    va_start(a, q); p = va_arg(a, void *); va_end(a); (void)fd;
    if (q == DRM_IOCTL_SET_MASTER) {
        asked++;
        if (master_errno) { errno = master_errno; return -1; }
        if (busy > 0) { busy--; errno = EBUSY; return -1; }
        return 0;
    }
    if (q == SPI_IOC_MESSAGE_1) {
        struct spi_xfer *x = p;
        if (spi_dead) { errno = EIO; return -1; }
        memset((void *)(uintptr_t)x->rx_buf, 0xff, x->len);
        ((unsigned char *)(uintptr_t)x->rx_buf)[1] = byte1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    static const int all[4][2] = { {1360,768}, {1920,1080}, {1024,600}, {800,480} };
    static drm_mode m[4];
    drm_conn c;
    int i, n = 0;
    if (!strcmp(argv[1], "mode")) {            /* mode <byte1|dead> <index of each mode listed> */
        if (!strcmp(argv[2], "dead")) spi_dead = 1; else byte1 = strtol(argv[2], 0, 16);
        for (i = 3; i < argc; i++, n++) {
            int k = atoi(argv[i]);
            m[n].hdisplay = all[k][0]; m[n].vdisplay = all[k][1];
            m[n].type = k ? 0x40 : 0x48;
        }
        memset(&c, 0, sizeof c); c.count_modes = n; c.modes = m;
        pick_mode(&c);
        printf("%dx%d\n", K.mode.hdisplay, K.mode.vdisplay);
    } else {                                   /* master <times busy> <errno> */
        busy = atoi(argv[2]); master_errno = atoi(argv[3]);
        take_screen(3);
        printf("asked %d waited %lld\n", asked, slept);
    }
    return 0;
}
"""


def _build(tmp, name, *args):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("Linux C; needs gcc on Linux")
    out = str(tmp / name)
    r = subprocess.run(["gcc", *args, "-o", out], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    return out


@pytest.fixture(scope="module")
def menu(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("s3panel")
    (tmp / "h.c").write_text(HARNESS)
    # a file stands in for the chain; nothing of EGL / GBM / KMS is reached
    exe = _build(tmp, "h", "-w", "-DSEL_COIN_DOOR", "-I", SEL, str(tmp / "h.c"),
                 "-no-pie", "-Wl,--unresolved-symbols=ignore-all")
    env = dict(os.environ, PADSELECT_SPI="/dev/zero")
    return lambda *a: subprocess.run([exe, *a], capture_output=True, text=True, env=env, check=True).stdout.strip()


@pytest.mark.parametrize("byte1,size", [("ff", "1920x1080"), ("ef", "1360x768"),
                                        ("df", "1024x600"), ("cf", "800x480")])
def test_the_menu_takes_the_mode_of_the_machines_own_panel(menu, byte1, size):
    assert menu("mode", byte1, "0", "1", "2", "3") == size


def test_other_buttons_in_that_byte_do_not_change_the_panel(menu):
    assert menu("mode", "f0", "0", "1", "2", "3") == "1920x1080"


def test_an_unreadable_panel_is_the_usual_one_then_the_preferred_mode(menu):
    assert menu("mode", "dead", "0", "1", "2", "3") == "1920x1080"
    assert menu("mode", "dead", "2", "0", "3") == "1360x768"
    assert menu("mode", "cf", "0", "1") == "1920x1080"      # the panel's mode is not listed


def test_the_menu_waits_for_the_splash_to_let_go_of_the_screen(menu):
    assert menu("master", "0", "0") == "asked 1 waited 0"
    assert menu("master", "7", "0") == "asked 8 waited 140"
    assert menu("master", "0", "25") == "asked 1 waited 0"  # ENOTTY: no real card, no wait
    asked, waited = menu("master", "99999", "0").split(" waited ")
    assert int(waited) == 5000                              # and never for ever


def test_a_refused_first_frame_is_asked_for_again():
    with open(os.path.join(SEL, "egl_kms.c"), encoding="utf-8") as f:
        frame = f.read().split("static void end_frame(")[1].split("\n}")[0]
    refused, took = frame.split("drmModeSetCrtc(")[1].split("} else {")[:2]
    assert "K.shown = 1" not in refused and "K.shown = 1" in took


KMS_MAIN = r"""
#include "s3kms.c"
static int shown;
void pad_s3_present_bo(uint32_t h, uint32_t w, uint32_t hh, uint32_t d) { (void)h; (void)w; (void)hh; (void)d; shown++; }
int main(void)
{
    drmModeRes *r = drmModeGetResources(3);     /* first, as every program does */
    drmModeConnector *a = drmModeGetConnector(3, CONN_ID), *b = drmModeGetConnector(3, CONN_ID + 1);
    struct gbm_bo *bo = gbm_bo_create(0, 1920, 1080, 0x34325258, 5);
    uint32_t fb = 0;
    int i;
    drmModeAddFB(3, 1920, 1080, 24, 32, 7680, gbm_bo_get_handle(bo).u32, &fb);
    printf("%d |", a->count_modes);
    for (i = 0; i < b->count_modes; i++) {
        shown = 0;
        drmModeSetCrtc(3, CRTC_ID + 1, fb, 0, 0, &b->connector_id, 1, b->modes + i);
        printf(" %s%s=%d", b->modes[i].name, b->modes[i].type & 8 ? "*" : "", shown);
    }
    puts("");
    return 0;
}
"""


def test_the_emulators_screen_is_as_strict_as_the_machines(tmp_path):
    (tmp_path / "k.c").write_text(KMS_MAIN)
    exe = _build(tmp_path, "k", "-w", "-I", os.path.dirname(S3KMS), str(tmp_path / "k.c"), "-ldl", "-lpthread")

    def run(**env):
        return subprocess.run([exe], capture_output=True, text=True, check=True,
                              env=dict(os.environ, **env)).stdout.strip()
    assert run() == "1 | 1360x768*=0 1920x1080=1 1024x600=0 800x480=0"
    assert run(PAD_S3_W="1360", PAD_S3_H="768") == "1 | 1360x768*=1 1920x1080=0 1024x600=0 800x480=0"
