"""PAD-2380: a Spike 3 build that can't fit is refused before its card is copied, and the
Write tab's early check says so before any replacement is staged.

The games volume is the small real ext2 filesystem of test_stern_space_preflight.py, in
place of the decrypted partition."""

import io
import os
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.core import ext4_grow
from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.core.registry import get_manufacturer, load_plugins
from pinball_decryptor.plugins.stern import (engine, spike3_card, spike3_modes, spike3_room,
                                             spike3_write)
from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
from tests.test_stern_space_hook_preflight import _MP4, _project
from tests.test_stern_space_preflight import V1, V2, _tiny_fs


class _Vol(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.size = len(data)


def _reader(free=200):
    vol = _Vol(bytes(_tiny_fs(free=free)))
    return Ext4Reader(vol, 0, vol.size)


def _file(tmp_path, name, n):
    p = tmp_path / name
    with open(p, "wb") as f:
        f.truncate(n)
    return str(p)


def test_growth_counts_only_what_a_file_adds_and_the_last_of_a_path():
    r = _reader()
    assert spike3_room.growth(r, [(V1, 1000)]) == []                 # smaller than the card's
    assert spike3_room.growth(r, [(V1, 3000 + 500), ("new/a.bin", 70)]) == [
        (500, V1), (70, "new/a.bin")]
    assert spike3_room.growth(r, [(V1, 9000), ("/" + V1, 3010)]) == [(10, V1)]


def test_a_build_that_fits_says_nothing_and_one_that_does_not_names_the_sizes():
    r = _reader()
    free = spike3_room.free_bytes(r)
    assert free > 0
    assert spike3_room.check(r, [(V1, 3000 + free)]) == ""
    why = spike3_room.check(r, [(V1, 3000 + free + 1), (V2, 3001)])
    assert "does not fit the card" in why and V1 in why
    assert "Use fewer or smaller replacements." in why
    assert why.refusal.fits is None         # no card of its own given: no bigger one to offer


def test_room_an_earlier_builds_modes_give_back_counts():
    r = _reader()
    free = spike3_room.free_bytes(r)
    assert spike3_room.check(r, [("a", free + 50)])
    assert spike3_room.check(r, [("a", free + 50)], freed=50) == ""


def test_the_build_is_refused_before_the_copy(tmp_path):
    r = _reader()
    big = _file(tmp_path, "big.asset", spike3_room.free_bytes(r) + 10000)
    small = _file(tmp_path, "small.asset", 3500)
    check = lambda jobs, mplan=None: spike3_write._check_room(
        r, jobs, None, None, [], mplan, False)
    check([(V1, small)])
    with pytest.raises(PipelineError) as e:
        check([(V1, big)])
    assert "does not fit the card" in str(e.value)
    # a mode's own files count too
    with pytest.raises(PipelineError):
        check([], NS(jobs=[], files=lambda: [("clip.bin", big, 0o644)]))


@pytest.fixture()
def spike3(monkeypatch):
    load_plugins()
    mfr = get_manufacturer("stern")
    era = mfr.current_era
    mfr.set_era("spike3")
    data = bytes(_tiny_fs(free=200))
    monkeypatch.setattr(spike3_card, "open_games", lambda *a, **k: _Vol(data))
    yield mfr
    mfr.set_era(era)


def test_the_early_check_refuses_videos_that_can_not_fit(spike3, tmp_path):
    free = spike3_room.free_bytes(_reader())
    proj = _project(tmp_path, {V1: ("mine.mp4", free + 50000)}, video_no_conversion=True)
    why = spike3.write_preflight("card.raw", assets_dir=str(proj))
    assert why and "does not fit the card" in why and V1 in why
    # that made-up card can't be grown, so no bigger SD card is offered (PAD-2509)
    assert why.refusal.fits is None


def test_the_early_check_offers_the_bigger_sd_card_that_fits(spike3, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import card_size, spike3_card_size
    monkeypatch.setattr(card_size, "supported", lambda: True)   # a Mac is offered no bigger card
    free = spike3_room.free_bytes(_reader())
    monkeypatch.setattr(spike3_card_size, "room",
                        lambda *a: ("64G", {"64G": free, "128G": free + 10 ** 6}))
    proj = _project(tmp_path, {V1: ("mine.mp4", free + 50000)}, video_no_conversion=True)
    why = spike3.write_preflight("card.raw", assets_dir=str(proj))
    assert card_size.bigger_card_offer(why.refusal) == ("64G", "128G")


def test_the_early_check_lets_a_build_that_fits_through(spike3, tmp_path):
    proj = _project(tmp_path, {V1: ("mine.mp4", 4000)}, video_no_conversion=True)
    assert spike3.write_preflight("card.raw", assets_dir=str(proj)) is None


def test_the_early_check_says_nothing_without_a_key(spike3, tmp_path, monkeypatch):
    def locked(*a, **k):
        raise spike3_card.Spike3KeyError("no key")
    monkeypatch.setattr(spike3_card, "open_games", locked)
    proj = _project(tmp_path, {V1: ("mine.mp4", 10 ** 7)}, video_no_conversion=True)
    assert spike3.write_preflight("card.raw", assets_dir=str(proj)) is None
