"""PAD-1711: a video mode whose picture is too big for the machine is refused in words when the card is built.

A Spike 2 takes a picture up to 2048 px a side; the Godzilla showcase's first sprite sheet was six frames in one
row, 2784 px wide, and the build stopped on the set writer's own error ("picture a3 is 2784x416 - 1 to 2048 a
side"), which names no picture a person knows. The build now says which picture and what to do, as the code modes'
own error, so Write and Try it report it as they report any mode that cannot go on a card.
"""
from tests import stern_cards
import json
import os
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from pinball_decryptor.core.video_mode import document as D, starters as ST  # noqa: E402
from pinball_decryptor.plugins.stern import video_mode_build as VMB  # noqa: E402

CARD = stern_cards.card(r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")


def _project(path):
    os.makedirs(os.path.join(path, "modes"))
    with open(os.path.join(path, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    return path


def test_a_picture_wider_than_the_machine_takes_is_refused_in_words(tmp_path):
    project = _project(str(tmp_path / "p"))
    md = os.path.join(project, "modes", "star_hopper")
    doc = ST.copy_into("star-hopper", md, "star-hopper", "")
    pic = next(p for p in doc["assets"]["pictures"] if p["id"] == "ship")
    path = os.path.join(md, *pic["file"].split("/"))
    with Image.open(path) as im:
        w, h = im.size
        wide = Image.new("RGBA", (w * 20, h), (0, 0, 0, 0))          # twenty frames in one row: 2400 px
        for k in range(20):
            wide.paste(im, (k * w, 0))
    assert wide.width > 2048
    wide.save(path)
    pic.update(frame_w=w, frame_h=h, frames=20)
    D.save(os.path.join(md, "video_mode.json"), doc)
    with pytest.raises(VMB.VideoModeBuildError) as e:
        VMB.build(project, "star_hopper", force=True)
    said = str(e.value)
    assert '"ship"' in said and "2400 x 70" in said and "2048 a side" in said and "rows" in said
    assert "a%d" % doc["assets"]["pictures"].index(pic) not in said.split('"ship"')[0]      # never the set's own name
