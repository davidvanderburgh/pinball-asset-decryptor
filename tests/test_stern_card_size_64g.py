"""A Spike 2 card for a 64 GB SD card (card_size.BIG).

Simon (2026-12-09): "HOW do we test a larger than 32Gb raw image on spike 2?"
- one game whose files need more than Stern's 32 GB card holds, mostly video.
Stern ships no 64 GB class, so the layout is Stern's 32 GB one with the games
partition longer by a whole 32 GB image, grown the way every bigger class is:
the extended partition moved verbatim to the end, the two MBR fields rewritten,
resize2fs (stubbed here, as in test_stern_card_size) filling the partition.
"""

import os

from pinball_decryptor.plugins.stern import card_size as cs
from tests.test_stern_card_size import P4_COUNT, TABLES, _FakeE2fs, _read, make_card

#: the 32 GB class's p3 and p4, each moved on by a whole 32 GB image
BIG_P3 = TABLES["32G"][0] + cs.CARD_SIZES["32G"] // 512
BIG_P4 = TABLES["32G"][1] + cs.CARD_SIZES["32G"] // 512


def test_the_64g_size_is_twice_sterns_32g_image():
    assert cs.BIG == "64G"
    assert cs.LAYOUT_SIZES["64G"] == 60718841856
    # under the smallest card sold as 64 GB (62 GB and up), and never one
    # of Stern's own classes, so never suggested
    assert cs.LAYOUT_SIZES["64G"] < 62 * 10 ** 9
    assert "64G" not in cs.CARD_SIZES
    assert cs.words("64G") == "64 GB"
    assert cs.layout_class(cs.LAYOUT_SIZES["64G"]) == "64G"
    assert cs.class_of(cs.LAYOUT_SIZES["64G"]) is None


def test_requested_takes_it(monkeypatch):
    monkeypatch.setenv(cs.ENV, "64g")
    assert cs.requested() == "64G"


def test_every_class_grows_to_it(tmp_path):
    for src in ("8G", "16G", "32G"):
        with open(make_card(tmp_path / (src + ".raw"), src, marks=False), "rb") as f:
            lay = cs.read_layout(f)
        delta, new = cs.plan(lay, "64G")
        assert delta > 0
        assert (new.p3_count, new.p4_start, new.p4_count) == (BIG_P3, BIG_P4, P4_COUNT)
        assert new.laid_out == cs.LAYOUT_SIZES["64G"]
        # /data and /dump keep their places relative to the extended partition
        assert [(e - new.p4_start, s - new.p4_start, c) for e, s, c in new.logicals] \
            == [(e - lay.p4_start, s - lay.p4_start, c) for e, s, c in lay.logicals]


def test_an_8g_card_grows_to_64g_with_its_partitions_moved(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "_E2fs", _FakeE2fs)
    _FakeE2fs.calls = []
    path = make_card(tmp_path / "c.raw")
    with open(path, "rb") as f:
        old = cs.read_layout(f)
    head = _read(path, 0, 446 + 32)
    p3 = _read(path, 712704 * 512, 512)
    region = _read(path, old.p4_start * 512, 2048 * 512 + 512)
    p6 = _read(path, old.logicals[1][1] * 512, 512)
    tail = _read(path, old.laid_out - 1024, 1024)

    assert cs.expand_image(str(path), "64G") is True

    assert os.path.getsize(path) == cs.LAYOUT_SIZES["64G"]
    with open(path, "rb") as f:
        new = cs.read_layout(f)
    assert (new.p3_count, new.p4_start) == (BIG_P3, BIG_P4)
    assert _read(path, 0, 446 + 32) == head
    assert _read(path, 712704 * 512, 512) == p3
    assert _read(path, new.p4_start * 512, len(region)) == region
    assert _read(path, new.logicals[1][1] * 512, 512) == p6
    assert _read(path, new.laid_out - 1024, 1024) == tail
    assert _FakeE2fs.calls == [(str(path), 712704 * 512, BIG_P3 * 512)]
    # a card already 64 GB has nothing to grow
    assert cs.expand_image(str(path), "64G") is False


def test_it_is_suggested_only_when_32g_is_too_small(tmp_path, monkeypatch):
    # Simon: the latest Heisei with all its assets "is refused by PAD because
    # it exceeds 32GB" - the refusal now names the 64 GB card
    monkeypatch.setattr(cs, "supported", lambda: True)
    c32 = make_card(tmp_path / "32.raw", "32G", marks=False)
    assert cs.target_for(str(c32), "64G") == "64G"
    assert cs.offered(str(c32)) == ["64G"]
    room = {"16S": 5, "16G": 6, "32G": 10, "64G": 100}
    assert cs.smallest_fit(50, room) == "64G"
    assert cs.smallest_fit(8, room) == "32G"
    assert cs.smallest_fit(200, room) is None
    # the smaller 16 GB card is still never named
    assert cs.smallest_fit(5, {"16S": 5, "64G": 100}) == "64G"


def test_the_refusal_names_the_64g_card():
    w = cs.WontFit(40 << 30, 20 << 30, fits="64G", fits_room=50 << 30,
                   current="32G")
    assert "Build it for a 64 GB SD card" in str(w)
    assert "Even a" not in str(w)


def test_a_build_names_it_in_its_file_name():
    from pinball_decryptor.webui.tabs import write
    assert "64G" in write.CARD_SIZE_CHOICES
    assert write._name_for_class(
        "godzilla_le-1_16_0_spike2.Release.8G.sdcard-modified.raw", "64G") \
        == "godzilla_le-1_16_0_spike2.Release.64G.sdcard-modified.raw"
    assert write._name_for_class("x.Release.64G.sdcard.raw", "32G") == "x.Release.32G.sdcard.raw"


def test_the_one_click_offer_names_the_64g_card():
    # PR #79 review: the refusal named the 64 GB card, but the Write Failed
    # dialog's one-click offer took only Stern's own sizes, so it never asked
    for cur in ("32G", "16G", "16S", "8G", None):
        w = cs.WontFit(40 << 30, 20 << 30, fits="64G", fits_room=50 << 30,
                       current=cur)
        assert cs.bigger_card_offer(w) == ((cur, "64G") if cs.supported()
                                           else None)
    # a card already built for 64 GB is offered nothing bigger
    w = cs.WontFit(40 << 30, 20 << 30, fits="64G", fits_room=50 << 30,
                   current="64G")
    assert cs.bigger_card_offer(w) is None
    # from the smaller 16 GB card a 64 GB SD card is said by its class
    # (Stern has no 64 GB image to name in bytes)
    assert cs.offer_question("16S", "64G").endswith(
        "has to be 64 GB or bigger.")
    assert cs.offer_question("32G", "64G").startswith(
        "Your assets no longer fit on a 32 GB SD card.")
    assert cs.offer_question(None, "64G").endswith(
        "has to be 64 GB or bigger.")
