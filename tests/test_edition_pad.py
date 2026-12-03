"""Simon (2026-12-03): EDITION as one of PAD's shared settings on sub-pages (folders).

"I want to get the Editions work done providing it changes nothing with functionality it is fine." On a game whose
service menu settings go on sub-pages (Godzilla 1.16), EDITION no longer takes a spare row of its own: it is a shared
setting like the others, its value kept by the runtime in /dump/pad_settings.state, and the card's boot program
(codeselect 3.3, images.conf ``edition=pad|edition|<n>|<default>``) reads the pick from that file at power-up - the
card's default while the file has no value for it yet. Everywhere else EDITION is still the game's own row, read off
the NVM mirror as before (PAD-495). codeselect's side is pinned in its headless check (test/headless.sh 13c)."""

import os

import pytest

from pinball_decryptor.plugins.stern import editions as Ed
from pinball_decryptor.plugins.stern import menu_settings as MS

RIG = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu")


@pytest.fixture()
def mk():
    import sys
    if RIG not in sys.path:
        sys.path.insert(0, RIG)
    import mkmulticard
    return mkmulticard


def _pad(n=2, default=1):
    return {"store": "pad", "key": "edition", "values": n, "default": default}


def _cfg(lo=1, hi=2, default=1, names="1 = Standard, 2 = 70th Anniversary"):
    return "option\t3\tedition\t%d\t%d\t%d\t2\tEdition (*)\t%s\n" % (lo, hi, default, names)


def test_the_settings_file_says_edition_is_a_shared_setting():
    assert Ed.in_settings_cfg(_cfg()) == {"values": 2, "help": "1 = Standard, 2 = 70th Anniversary", "default": 1,
                                          "fixed": False}
    # left out of the menu (fixed): one value, so how many editions is the card's to say
    assert Ed.in_settings_cfg(_cfg(2, 2, 2))["values"] is None
    assert Ed.in_settings_cfg("option\t3\tmusic_mode\t1\t2\t1\t2\tMusic Mode\tx\n") is None
    assert Ed.in_settings_cfg("") is None and Ed.in_settings_cfg(None) is None


def test_the_card_line_of_that_kind(mk):
    text = mk.render_images_conf(["p3", "p7:img1"], ["STANDARD", "70TH"], edition=_pad(default=2))
    assert "edition=pad|edition|2|2" in text.splitlines()
    assert mk.parse_images_conf(text)["edition"] == _pad(default=2)
    with pytest.raises(mk.Refused, match="offers 3 editions and the card has 2 images"):
        mk.render_images_conf(["p3", "p7"], edition=_pad(3))
    with pytest.raises(mk.Refused, match="short word"):
        mk.check_edition({"store": "pad", "key": "Not A Key!", "values": 2})


def test_an_older_menu_is_refused_the_settings_file_kind(mk, tmp_path):
    conf = mk.render_images_conf(["p3", "p7"], edition=_pad())
    old = tmp_path / "old"
    old.write_bytes(b"\x7fELF...codeselect 3.2 - Spike 2 boot-time code selector\x00")
    with pytest.raises(mk.Refused, match="codeselect 3.3 or later"):
        mk.check_selector_reads_conf(str(old), conf)
    new = tmp_path / "new"
    new.write_bytes(b"\x7fELF...codeselect 3.3 - Spike 2 boot-time code selector\x00")
    mk.check_selector_reads_conf(str(new), conf)


def _plan(mk, monkeypatch, cfgs, program=b"elf"):
    """Two images, each a program with no EDITION row and a settings file *cfgs[k]*."""
    import contextlib

    class Plan:
        def devices(self):
            return ["p3"] + ["p7:img%d" % k for k in range(1, len(cfgs))]

    class Reader:
        def read_file_bytes(self, node):
            return program

    monkeypatch.setattr(mk, "plan_tree_source", lambda plan, k: ("ed%d.raw" % k, 3, k))
    monkeypatch.setattr(mk, "tree_root_inode", lambda r, sub: sub)
    monkeypatch.setattr(mk, "tree_game", lambda r, root: ("godzilla_le", "/godzilla_le/game", 9, root))
    monkeypatch.setattr(mk, "open_source", lambda path, part: (contextlib.nullcontext(), Reader()))
    monkeypatch.setattr(mk, "game_identity", lambda elf, title: {"version": "1.16.0"})
    monkeypatch.setattr(mk, "_image_settings_cfg", lambda plan, k, path: cfgs[k])
    monkeypatch.setattr(Ed, "in_program", lambda elf: None)

    class Table:
        count = 0
    monkeypatch.setattr(mk._stern_plugins()[3], "AdjustmentTable", lambda elf: Table())
    return Plan()


def test_the_card_reads_edition_from_each_image_s_settings_file(mk, monkeypatch):
    assert mk.edition_for_plan(_plan(mk, monkeypatch, [_cfg(default=2), _cfg(default=2)])) == _pad(default=2)
    # left out of the menu at edition 2 in both: that edition, always
    assert mk.edition_for_plan(_plan(mk, monkeypatch, [_cfg(2, 2, 2), _cfg(2, 2, 2)])) == _pad(default=2)
    with pytest.raises(mk.Refused, match="start on different EDITION values"):
        mk.edition_for_plan(_plan(mk, monkeypatch, [_cfg(default=1), _cfg(default=2)]))
    with pytest.raises(mk.Refused, match="names the editions"):
        mk.edition_for_plan(_plan(mk, monkeypatch, [_cfg(), _cfg(names="1 = A, 2 = B")]))
    with pytest.raises(mk.Refused, match="has no EDITION in its menu"):
        mk.edition_for_plan(_plan(mk, monkeypatch, [_cfg(), ""]))


def test_one_kind_per_card(mk, monkeypatch):
    plan = _plan(mk, monkeypatch, [_cfg(), _cfg()])
    calls = iter([{"values": 2, "help": "1 = Standard, 2 = 70th Anniversary", "id": 35}, None])
    monkeypatch.setattr(Ed, "in_program", lambda elf: next(calls))
    with pytest.raises(mk.Refused, match="Write every edition with the same service menu layout"):
        mk.edition_for_plan(plan)


def test_edition_is_shared_only_on_sub_pages():
    assert MS.EDITION in MS.NOT_SHARED and MS.EDITION not in MS.PAGES_NOT_SHARED
    assert MS.EDITION in MS.FIXED_OK
