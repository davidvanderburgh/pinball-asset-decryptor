"""PAD-1913: Keep my network settings failed a Write of a card built from the same project.

DoomWalrus666 ticked Keep my network settings (remote access and the 5 GHz Wi-Fi start-up) and the Write
failed with "Nothing could be written".  The tick builds a copy of the image from a project holding only the
network options; the 5 GHz choice also changes six lines of the game's network menus, and on a card that
already had them (built from this project) that change had nothing left to write, so the build aborted where
remote access alone builds an empty, complete image.  Real stock card: skipped without it.
"""
from tests import stern_cards
import os

import pytest

from pinball_decryptor.core import card_extras, network_keep
from pinball_decryptor.core import wifi_card as W

STOCK = "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"


def _stock():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for folder in (os.environ.get("PAD_STOCK_MODES_CARDS"), os.path.join(here, "images", "Stern", "spike2"),
                   r"D:\Pinball\images\Stern\spike2"):
        if folder and os.path.isfile(stern_cards.in_library(folder, STOCK)):
            return stern_cards.in_library(folder, STOCK)
    return None


def _build(src, assets, out, logs):
    from pinball_decryptor.plugins.stern.pipeline import SternWritePipeline
    res = {}
    SternWritePipeline(src, assets, out, lambda m, lvl="info": logs.append((lvl, m)), lambda *a, **k: None,
                       lambda *a, **k: None, lambda ok, msg="": res.update(ok=ok, msg=msg)).run()
    return res


def _program(path):
    from pinball_decryptor.plugins.stern.explorer import CardImage
    with CardImage(path) as c:
        _t, part, fw = c.adjustment_table()
        return bytes(c.read_firmware(part, fw))


def test_keep_network_copy_of_a_card_built_with_the_5ghz_wording(tmp_path):
    stock = _stock()
    if stock is None:
        pytest.skip("no stock %s on this machine" % STOCK)
    project = tmp_path / "project"
    project.mkdir()
    card_extras.save_wifi(str(project), True, True)
    logs = []
    card1 = str(tmp_path / "card1.raw")
    assert _build(stock, str(project), card1, logs).get("ok"), logs[-3:]
    # what Keep my network settings builds: a project of only the network options, on the built card
    only = tmp_path / "netonly"
    only.mkdir()
    network_keep.stage_project(str(project), str(only))
    logs = []
    card2 = str(tmp_path / "card2.raw")
    res = _build(card1, str(only), card2, logs)
    assert res.get("ok"), res
    assert not any("Nothing could be written" in str(m) for _l, m in logs)
    prog = _program(card2)
    assert b"2.4GHz" not in prog and all(new.encode() in prog for _old, new in W.MENU_TEXT)
