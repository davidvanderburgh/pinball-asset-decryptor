"""PAD-2500: on a JJP or Barrels of Fun multi-boot machine each game can keep its own settings and scores.

The conf lines, the builders' flags, the app's arguments and words here; the machine's side (the hand-over
when a game boots) is tools/spike2_emu/codeselect/test/padselect_stores_test.sh, run below where there is a
Linux shell to run it.
"""
import argparse
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ("spike2_emu", "jjp_emu", "bof_emu"):
    if os.path.join(ROOT, "tools", d) not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, "tools", d))

import mkbofmulti as mb      # noqa: E402
import mkjjpmulti as mj      # noqa: E402
import mkmulticard as mkc    # noqa: E402

from pinball_decryptor.webui import multiboot_core as mt      # noqa: E402
from pinball_decryptor.webui.multiboot_backend import BACKENDS      # noqa: E402

SH = os.path.join(ROOT, "tools", "spike2_emu", "codeselect")


def _jjp(**kw):
    ex = kw.pop("existing", None)
    return mj.conf_for_args(mj.DEVICES, argparse.Namespace(**kw), existing=ex, default_titles=["A", "B"])


def _lines(text):
    return [ln for ln in text.splitlines() if ln.startswith(("scores=", "hiscores="))]


def test_jjp_conf_names_the_stores_and_an_inject_keeps_them():
    assert _lines(_jjp()) == []                         # an install nobody splits is what it was
    text = _jjp(own_scores=";modded", hiscores="shared;shared")
    assert _lines(text) == ["scores=1|modded", "hiscores=0|shared", "hiscores=1|shared"]
    old = mj.parse_images_conf(text)
    assert old["scores"] == {1: "modded"} and old["hiscores"] == {0: "shared", 1: "shared"}
    assert _lines(_jjp(existing=old)) == _lines(text)                       # no flag: kept
    assert _lines(_jjp(existing=old, own_scores="", hiscores="")) == []     # '' = every image shares again


def test_bof_conf_names_the_stores():
    def conf(**kw):
        return mb.render_conf(["GDCraze.x86_64", "pad_image1.bin"], ["A", "B"], [], 0, 15, [], None, None, None, {}, **kw)
    assert _lines(conf()) == []
    text = conf(scores={1: "sarah"}, hiscores={0: "shared", 1: "sarah"})
    assert _lines(text) == ["scores=1|sarah", "hiscores=0|shared", "hiscores=1|sarah"]
    got = mb.parse_conf(text)
    assert got["scores"] == {1: "sarah"} and got["hiscores"] == {0: "shared", 1: "sarah"}


@pytest.mark.parametrize("bad", ["../x", ".hid", "a b", "x" * 65])
def test_a_name_that_is_no_folder_name_is_refused_written_and_dropped_read(bad):
    with pytest.raises(mkc.Refused):
        _jjp(own_scores=";" + bad)
    text = _jjp() + "scores=1|%s\n" % bad
    assert mj.parse_images_conf(text)["scores"] == {}


def test_a_store_for_an_image_that_is_not_there_is_refused():
    with pytest.raises(mkc.Refused):
        _jjp(own_scores=";;third")


@pytest.mark.parametrize("key", ["jjp", "bof"])
def test_the_app_sends_the_stores_to_build_and_menu_changes(key, tmp_path):
    ext = {"jjp": ".iso", "bof": ".fun"}[key]
    rows = [mt.ImageRow(path="D:/a%d/x%s" % (i, ext), title="G%d" % i) for i in range(2)]
    # its own scores, the shared settings: the case that hands a table from game to game
    mt.set_row_scores(rows[1], False, True, [rows[0]])
    form = mt.MultibootForm(images=rows, out="D:/out/x" + ext, platform=key, timeout=10, default=0, volume=30)
    for args in (mt.build_args(form), mt.inject_args(form, form.out)):
        assert args[args.index("--own-scores") + 1] == ";"
        assert args[args.index("--hiscores") + 1] == "shared;g1"
    if key == "jjp":
        args = mt.jjp_update_args(form, form.out)
        assert args[args.index("--hiscores") + 1] == "shared;g1"


def test_which_makers_offer_it_and_what_the_note_promises():
    assert {k for k, b in BACKENDS.items() if b.own_stores} == {"stern", "s3", "jjp", "bof"}
    assert {k for k, b in BACKENDS.items() if b.cabinet_values} == {"jjp", "bof"}
    for k in ("jjp", "bof"):
        note = mt.scores_note(BACKENDS[k])
        assert "Prices, credits, volume, coil strengths and network" in note and "free play" not in note
    assert mt.scores_note(BACKENDS["stern"]) == mt.SCORES_NOTE


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("dash"),
                    reason="the machine's shells (Linux)")
def test_the_launchers_hand_the_stores_over():
    r = subprocess.run(["bash", os.path.join(SH, "test", "padselect_stores_test.sh")], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=240)
    assert r.returncode == 0, "\n".join(ln for ln in r.stdout.splitlines() if not ln.startswith("ok"))[-3000:]
