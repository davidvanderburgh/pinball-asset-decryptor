"""The TEST CARD entry has a picture on the boot menu (Simon, 2026-12-27: the multi-boot screen "shows nothing at all
for the test card image. Just a blank area with "test card" in text below it. I want the blank area replaced with
something less boring")."""
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad1279_test_pictures import _app_form, mbc, mk     # noqa: E402,F401

CS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "codeselect")

MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include "testpics.h"
int main(int c, char **v)
{
    int w = atoi(v[1]), h = atoi(v[2]), i;
    unsigned char *p = malloc((size_t)w * h * 4);
    (void)c;
    testpics_tile(p, w * 4, w, h);
    for (i = 0; i < w * h; i++) fwrite(p + i * 4, 1, 3, stdout);
    free(p);                /* the leak checker fails the run otherwise */
    return 0;
}
"""


def test_the_preview_shows_the_entry_as_the_card_will(tmp_path, mk):
    form = _app_form(tmp_path)
    assert "image=testcard" not in mbc.write_preview_conf(form)
    form.test_entry = True
    lines = mbc.write_preview_conf(form).splitlines()
    images = [ln for ln in lines if ln.startswith("image=")]
    assert images[-1] == "image=%s|%s|%s" % (mk.TEST_ENTRY_DEVICE, mk.TEST_ENTRY_TITLE, mk.TEST_ENTRY_SUBTITLE)


def test_the_spike_3_preview_says_what_a_spike_3_card_says(tmp_path):
    """PAD-2793: its menu plays sounds too, so its entry says what a Spike 2 card's does."""
    s3 = open(os.path.join(os.path.dirname(os.path.dirname(CS)), "spike3_emu", "mks3multi.py"), encoding="utf-8").read()
    assert re.search(r'^TEST_ENTRY_SUBTITLE = mkc.TEST_ENTRY_SUBTITLE$', s3, re.M)
    subtitle = "test pictures, videos, scenes and sounds"
    form = _app_form(tmp_path, platform="s3", test_entry=True)
    images = [ln for ln in mbc.write_preview_conf(form).splitlines() if ln.startswith("image=")]
    assert images[-1] == "image=testcard|TEST CARD|" + subtitle


@pytest.mark.skipif(not shutil.which("gcc") or os.name == "nt", reason="no C compiler here")
@pytest.mark.parametrize("w,h", [(400, 300), (300, 300), (560, 315), (9, 200)])
def test_the_picture_fills_any_panel(tmp_path, w, h):
    src, exe = tmp_path / "t.c", tmp_path / "t"
    src.write_text(MAIN)
    subprocess.run(["gcc", "-fsanitize=address,undefined", "-I", CS, "-o", str(exe), str(src),
                    os.path.join(CS, "testpics.c"), os.path.join(CS, "colour.c"), "-lm"], check=True)
    px = subprocess.run([str(exe), str(w), str(h)], check=True, stdout=subprocess.PIPE).stdout
    assert len(px) == w * h * 3
    colors = {px[i:i + 3] for i in range(0, len(px), 3)}
    assert len(colors) > (20 if w < 50 else 500)


def test_a_card_with_its_own_picture_for_the_entry_keeps_it():
    src = open(os.path.join(CS, "codeselect.c"), encoding="utf-8").read()
    assert re.search(r"if \(!pic && i == m->testcard_card\)", src)
