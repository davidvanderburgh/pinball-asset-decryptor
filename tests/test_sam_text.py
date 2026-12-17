"""PAD-2159: the Text tab on a Stern SAM code update (plugins/stern/sam_text).

A synthetic image holds a few NUL-ended lines and the five-language message
groups that point at them; the real-file test runs when the library is on
this machine.
"""

import os
import struct

import pytest

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.stern import sam_text

BASE = sam_text.BASE


def _image():
    """``(bytearray, {text: offset})``: lines at 4-byte aligned offsets, a
    group of five pointers per line, a line German-only, and one in
    lowercase the fonts can't draw."""
    img = bytearray(0x4000)
    where = {}
    off = 0x100
    for text in ("GAME OVER", "FREE PLAY", "%d CREDITS", "SPIEL AUS",
                 "lower case"):
        where[text] = off
        b = text.encode() + b"\0"
        img[off:off + len(b)] = b
        off += (len(b) + 3) // 4 * 4 + 4       # 4 spare NULs after each
    g = 0x2000
    for en, de in (("GAME OVER", "SPIEL AUS"), ("FREE PLAY", "FREE PLAY"),
                   ("%d CREDITS", "%d CREDITS"), ("lower case", "lower case")):
        ptrs = [where[en], where[de], where[en], where[en], where[en]]
        struct.pack_into("<6I", img, g, *[BASE + p for p in ptrs], 0)
        g += 24
    return img, where


def test_scan_offers_the_lines_the_groups_point_at():
    img, _where = _image()
    rows = {r["original"]: r for r in sam_text.scan(bytes(img))}
    assert set(rows) == {"GAME OVER", "FREE PLAY", "%d CREDITS", "SPIEL AUS"}
    # its own bytes and the padding up to the next line, less the NUL
    assert rows["GAME OVER"]["budget"] == 15
    assert all(r["fixed"] for r in rows.values())


def test_plan_writes_in_place_and_reports_the_sum_change():
    img, where = _image()
    before = bytes(img)
    changes, done, skipped = sam_text.plan(img, {"GAME OVER": "pad over!"})
    assert done == ["GAME OVER"] and skipped == []
    off = where["GAME OVER"]
    assert img[off:off + 10] == b"PAD OVER!\0"      # upper-cased for the DMD
    (lo, hi, delta), = changes
    assert sum(img[lo:hi]) - sum(before[lo:hi]) == delta
    assert img[:lo] == before[:lo] and img[hi:] == before[hi:]


@pytest.mark.parametrize("edit", [
    {"GAME OVER": "A LINE FAR TOO LONG TO FIT"},     # past its room
    {"%d CREDITS": "CREDITS"},                       # lost its %-code
    {"FREE PLAY": "FREE {PLAY}"},                    # no glyph for { }
    {"NOT A LINE": "X"},
])
def test_plan_refuses_what_cannot_be_written(edit):
    img, _where = _image()
    before = bytes(img)
    changes, done, skipped = sam_text.plan(img, edit)
    assert (changes, done, skipped) == ([], [], list(edit))
    assert bytes(img) == before


def test_extract_keeps_typed_replacements(tmp_path):
    img, _where = _image()
    assert sam_text.extract_text(bytes(img), str(tmp_path)) == 4
    rows = text_manifest.load(str(tmp_path))
    for r in rows:
        if r["original"] == "FREE PLAY":
            r["replacement"] = "PLAY FREE"
    text_manifest.save(str(tmp_path), rows)
    sam_text.extract_text(bytes(img), str(tmp_path))
    kept = {r["original"]: r["replacement"]
            for r in text_manifest.load(str(tmp_path))}
    assert kept["FREE PLAY"] == "PLAY FREE"
    assert text_manifest.changed(str(tmp_path)) == {
        sam_text.PATH: [("FREE PLAY", "PLAY FREE")]}


def test_patch_applies_the_text_tab(tmp_path):
    img, where = _image()
    sam_text.extract_text(bytes(img), str(tmp_path))
    rows = text_manifest.load(str(tmp_path))
    for r in rows:
        if r["original"] == "%d CREDITS":
            r["replacement"] = "%d coins"
    text_manifest.save(str(tmp_path), rows)
    changes, n, skipped = sam_text.patch(img, bytes(img), str(tmp_path))
    assert n == 1 and not skipped and changes
    off = where["%d CREDITS"]
    assert img[off:off + 9] == b"%d COINS\0"


def test_stern_sam_offers_the_text_tab_fixed_length():
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
    m = SternManufacturer()
    m._era = "sam"
    assert m.capabilities.replace_text
    assert m.text_can_grow is False


_TRON = r"D:\Pinball\images\Stern\sam\trn_174h.bin"


@pytest.mark.skipif(not os.path.isfile(_TRON), reason="no SAM library here")
def test_real_tron_offers_its_attract_lines():
    with open(_TRON, "rb") as f:
        data = bytearray(f.read())
    rows = {r["original"]: r for r in sam_text.scan(bytes(data))}
    assert len(rows) > 3000
    for line in ("GAME OVER", "FREE PLAY", "INSERT COINS", "PRESS START"):
        assert line in rows
    changes, done, _ = sam_text.plan(data, {"GAME OVER": "PAD OVER!"})
    assert done == ["GAME OVER"] and changes
