"""The Write's question about a bigger SD card, for an original made as small
as it can be (Simon, 2026-12-23).

His original was 6.28 GB, no Stern size, and the build needed more room than
it had.  PAD asked "Would you like to change the size requirement to 8 GB?".
Yes logged "SD card size is now 8 GB; building again", built at the same size
(the 8 GB choice was dropped in three places) and asked again, for ever.
Simon: 8 GB is worth keeping, "it may be handy for older machines", and the
message should tell the user that an X GB card is needed for this Write."""

import os

import pytest

from pinball_decryptor.plugins.stern import card_size as cs
from pinball_decryptor.webui.tabs import write as write_mod
from tests.test_stern_card_size import _FakeE2fs, _read
from tests.test_webui_card_size import (ENV, _refusal, _refused_run,
                                        make_card, point_at, values, wait_for)
from tests.webui_harness import web_app

#: 1.58 GB off Stern's 8 GB card: the 6.28 GB original
CUT = 2048 * 1504


@pytest.fixture(autouse=True)
def _can_grow_here(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(cs, "supported", lambda: True)
    monkeypatch.setattr(write_mod, "card_size_supported",
                        lambda platform=None: True)
    monkeypatch.setattr(write_mod, "_GROW_HERE",
                        {"why": "", "at": 1e18, "busy": False})


def test_a_build_asked_for_8_gb_is_made_at_8_gb(tmp_path, monkeypatch):
    small = str(make_card(tmp_path / "small.raw", cut=CUT))
    stock = str(make_card(tmp_path / "stock.raw"))
    monkeypatch.setenv(cs.ENV, "8G")
    assert cs.requested() == "8G"
    assert cs.preflight(small, cs.requested(), tools=False) == "8G"
    assert cs.offered(small)[0] == "8G"
    # one that is Stern's 8 GB size already keeps its own
    assert cs.preflight(stock, cs.requested(), tools=False) is None
    assert "8G" not in cs.offered(stock)


def test_the_write_tab_offers_8_gb_for_a_smaller_original_only(tmp_path):
    small = make_card(tmp_path / "small.raw", cut=CUT)
    stock = make_card(tmp_path / "stock.raw")
    with web_app(tmp_path, mfr="stern", settings={"card_size": "8G"}) as w:
        assert w.window.card_size_choice() == "8G"      # saved, and kept
        assert os.environ.get(ENV) == "8G"
        point_at(w, small)
        assert wait_for(w, lambda: w.state("write")["card_size_cap"])
        s = w.state("write")
        assert values(s) == ["", "8G", "16S", "16G", "32G", "64G"]
        assert s["card_size_options"][1]["label"] == "8 GB card"
        assert s["card_size_shown"] == "8G"
        assert "7.86 GB and needs an SD card of at least 8 GB" in (
            s["card_size_note"])
        assert not w.run(w.window.card_size_problem)
        point_at(w, stock)
        assert wait_for(w, lambda: "an 8 GB card."
                        in w.state("write")["card_size_note"])
        s = w.state("write")
        assert values(s) == ["", "16S", "16G", "32G", "64G"]
        assert s["card_size_shown"] == ""


def test_yes_to_8_gb_builds_at_8_gb_and_never_asks_it_twice(tmp_path,
                                                             monkeypatch):
    refusal = _refusal(current=None, fits="8G")
    with web_app(tmp_path, mfr="stern") as w:
        msgs, again = _refused_run(w, tmp_path, monkeypatch, refusal, "yes")
        assert [m["title"] for m in msgs] == ["SD card size"]
        assert msgs[0]["message"] == (
            "This Write needs an 8 GB SD card or bigger. Build it for 8 GB?")
        assert wait_for(w, lambda: again)
        assert w.run(w.window.card_size_choice) == "8G"
        assert os.environ.get(ENV) == "8G"
        # refused for the same size all the same: said, not asked again
        msgs, again = _refused_run(w, tmp_path, monkeypatch, refusal, "yes")
        assert [m["title"] for m in msgs] == ["Write Failed"]
        w.drain()
        assert not again
        # a bigger size is another question
        msgs, again = _refused_run(
            w, tmp_path, monkeypatch, _refusal(current="8G", fits="16G"),
            "yes")
        assert [m["title"] for m in msgs] == ["SD card size"]
        assert wait_for(w, lambda: again)


def test_a_write_the_user_starts_may_ask_again(tmp_path, monkeypatch):
    refusal = _refusal(current=None, fits="8G")
    with web_app(tmp_path, mfr="stern") as w:
        start = w.app._start_write
        _refused_run(w, tmp_path, monkeypatch, refusal, "yes")
        monkeypatch.setattr(type(w.app), "_extras_form_problem",
                            lambda self: "stop here")
        w.answers[:] = []
        w.run(lambda: start(again=True))
        assert w.app._card_sizes_tried == ["8G"]
        w.run(start)
        assert w.app._card_sizes_tried == []


def test_the_question_and_the_refusal_name_the_same_size():
    for fits, needs in (("8G", "an 8 GB"), ("16G", "a 16 GB"),
                        ("32G", "a 32 GB"), ("64G", "a 64 GB")):
        q = cs.offer_question(None, fits)
        assert q == ("This Write needs %s SD card or bigger. Build it for "
                     "%s?" % (needs, cs.words(fits)))
        text = str(_refusal(current=None, fits=fits))
        assert "Build it for %s SD card if" % needs in text
    assert "a 8 GB" not in cs.bigger_card("8G", 10 ** 9)
    assert "a 8 GB" not in str(_refusal(current="16G", at="8G", fits=None))


@pytest.mark.parametrize("cut", [CUT, 2048 * 400], ids=["apart", "overlap"])
def test_a_small_card_grows_to_8_gb(tmp_path, monkeypatch, cut):
    """Growing by less than the settings and log partitions take (634 MB),
    their new place overlaps the old one: the check read the old copy back,
    which the move had just written over, and refused every such build."""
    monkeypatch.setattr(cs, "_E2fs", _FakeE2fs)
    path = str(make_card(tmp_path / "small.raw", cut=cut))
    with open(path, "r+b") as f:
        old = cs.read_layout(f, any_size=True)
        for _ebr, start, count in old.logicals:
            f.seek(start * 512)
            f.write(b"DATA" * 1024)
            f.seek((start + count) * 512 - 4096)
            f.write(b"TAIL" * 1024)
    assert cs.expand_image(path, "8G") is True
    assert os.path.getsize(path) == cs.CARD_SIZES["8G"]
    with open(path, "rb") as f:
        new = cs.read_layout(f)
    assert cs.class_of(new.laid_out) == "8G"
    for _ebr, start, count in new.logicals:
        assert _read(path, start * 512, 4096) == b"DATA" * 1024
        assert _read(path, (start + count) * 512 - 4096, 4096) == (
            b"TAIL" * 1024)
