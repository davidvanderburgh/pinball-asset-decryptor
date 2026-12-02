"""PAD-1821: how much free room a card made as small as it can be keeps.

"Make the image as small as it can be" cut a build down to what it holds plus
268 MB, too little for the code updates and files sent to the machine later;
left at full size, a card built for a 32 GB SD card is a 20 GB+ file.  The
Write tab's "Free room to keep" (PAD_STERN_CARD_FIT_SPARE, whole GB) sets the
room the cut keeps.  Pinned on the real figures of a Godzilla Premium 1.16
retheme (2.17 GB usable at Stern's 8 GB size), the byte moves stood in for as in
test_stern_card_size_fit.
"""

import os

import pytest

from pinball_decryptor.plugins.stern import card_size as cs
from tests.test_stern_card_size import make_card
from tests.test_stern_card_size_fit import (GZ_INODES, GZ_RETHEME, _layout,
                                            fit_reads)  # noqa: F401
from tests.test_stern_card_size_small import _FakeShrink

GB = 10 ** 9


@pytest.fixture(autouse=True)
def _no_spare_env(monkeypatch):
    monkeypatch.setenv(cs.FIT_SPARE_ENV, "")
    monkeypatch.delenv(cs.FIT_SPARE_ENV)


def test_the_choices_and_their_bytes(monkeypatch):
    assert cs.FIT_SPARE_CHOICES[0] == ""
    assert cs.fit_spare() == cs.FIT_SPARE
    assert cs.fit_spare_bytes("") == cs.FIT_SPARE
    assert cs.fit_spare_bytes("4") == 4 * GB
    # anything not offered is the least, never a surprise
    for junk in ("5", "-1", "abc", None, "0", "4.5"):
        assert cs.norm_fit_spare(junk) == ""
        assert cs.fit_spare_bytes(junk) == cs.FIT_SPARE
    monkeypatch.setenv(cs.FIT_SPARE_ENV, "3")
    assert cs.fit_spare() == 3 * GB
    assert cs.spare_words(3 * GB) == "3 GB"
    assert cs.spare_words(cs.FIT_SPARE) == "268 MB"


@pytest.mark.parametrize("choice", ["1", "2"])
def test_the_fit_keeps_the_room_asked_for(choice):
    """The shortest whole-MiB layout with that much usable; one MiB shorter
    has less."""
    spare = cs.fit_spare_bytes(choice)
    old = _layout("8G")
    new = cs.fit_layout(old, GZ_RETHEME, GZ_INODES, spare=spare)
    least = cs.fit_layout(old, GZ_RETHEME, GZ_INODES)
    assert new.p4_start % cs.ALIGN == 0
    assert least.size < new.size < old.size

    def usable(p3c):
        return cs.usable_blocks(GZ_RETHEME, p3c * 512 // 4096) * 4096
    assert usable(new.p3_count) >= spare
    assert usable(new.p3_count - cs.ALIGN) < spare


def test_more_room_than_the_card_has_keeps_its_size():
    # 2.17 GB usable at 8 GB: 3 GB can't be kept there
    assert cs.fit_layout(_layout("8G"), GZ_RETHEME, GZ_INODES,
                         spare=3 * GB, min_cut=0) is None


def test_the_estimate_at_each_sd_card_size(monkeypatch):
    """What the Write tab's note says: at the original's own size a 4 GB room
    can't be kept, built for a 32 GB SD card it comes out 9.72 GB (not the
    31 GB of the whole card), and each GB kept is about a GB of file."""
    monkeypatch.setattr(cs, "p3_space", lambda reader: GZ_RETHEME)
    monkeypatch.setattr(cs, "inodes_used", lambda reader: GZ_INODES)
    monkeypatch.setattr("pinball_decryptor.plugins.stern.ext4.Ext4Reader",
                        lambda *a: None)
    lay = _layout("8G")
    monkeypatch.setattr(cs, "read_layout", lambda f, *a, **k: lay)
    spares = [cs.fit_spare_bytes(c) for c in cs.FIT_SPARE_CHOICES]
    est = cs.fit_estimates(os.devnull, spares, ["16G", "32G"])
    assert est[None][cs.FIT_SPARE] == (5931794432, True)
    assert est[None][4 * GB] == (cs.LAYOUT_SIZES["8G"], False)
    size, cut = est["32G"][4 * GB]
    assert cut and cs.size_words(size) == "9.72 GB"
    assert est["16G"][4 * GB] == est["32G"][4 * GB]
    sizes = [est["32G"][s][0] for s in spares]
    assert sizes == sorted(sizes)
    one, two = est["32G"][1 * GB][0], est["32G"][2 * GB][0]
    assert GB <= two - one < 1.05 * GB
    # the old single-room estimate is the least room's
    assert cs.fit_estimate(os.devnull) == 5931794432


def test_fit_image_keeps_the_room_from_the_env(tmp_path, fit_reads,
                                               monkeypatch):
    monkeypatch.setenv(cs.FIT_SPARE_ENV, "1")
    path = make_card(tmp_path / "c.raw", "8G")
    lines = []
    assert cs.fit_image(str(path),
                        log=lambda m, k="": lines.append(m)) is True
    want = cs.fit_layout(_layout("8G"), GZ_RETHEME, GZ_INODES, spare=GB)
    assert os.path.getsize(path) == want.size
    assert cs.size_words(want.size) == "6.68 GB"
    assert "with 1.00 GB of it left free" in lines[0]


def test_fit_image_that_cant_keep_the_room_says_so(tmp_path, fit_reads,
                                                   monkeypatch):
    monkeypatch.setenv(cs.FIT_SPARE_ENV, "4")
    path = make_card(tmp_path / "c.raw", "8G", marks=False)
    lines = []
    assert cs.fit_image(str(path),
                        log=lambda m, k="": lines.append(m)) is False
    assert os.path.getsize(path) == cs.CARD_SIZES["8G"]
    assert _FakeShrink.calls == []
    assert lines == [
        "The image keeps its size: its games partition has 2.17 GB free, "
        "less than the 4 GB asked to be kept free. For more room, build it "
        "for a bigger SD card."]


def test_the_build_log_names_the_room(monkeypatch):
    from pinball_decryptor.plugins.stern import engine
    monkeypatch.setenv(cs.FIT_ENV, "1")
    monkeypatch.setenv(cs.FIT_SPARE_ENV, "4")
    monkeypatch.delenv(cs.FIXED_ENV, raising=False)
    monkeypatch.setattr(cs, "supported", lambda: True)
    monkeypatch.setattr(cs, "fit_refusal", lambda p: "")
    monkeypatch.setattr(cs, "_E2fs", lambda: None)
    lines = []
    assert engine._fit_asked("x.raw", lambda m, k="": lines.append(m)) is True
    assert "with 4 GB of it left free" in lines[0]
