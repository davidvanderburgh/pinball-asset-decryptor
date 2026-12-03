"""Simon (2026-12-03): "Stern could break all this in an update and it may not work in other Stern spike 2 games if they
use that folder" - "Yes, remove it". Special Settings is an ordinary folder, so an owner's layout needs no page of our
own: the folders are planned even on a game whose unused page (category 15) is in use, and on a game where it is free
the page is left alone unless something of ours is on it."""
import struct

import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

from tests.test_svcmenu_sub_pages import _elf, _tree_jobs, _tree_project


def _name_offsets(t):
    line = MS.category_name_line(t, MS.OWN_CATEGORY)
    return {t._off(va) for va in struct.unpack_from("<5I", t.data, line)}


def test_folders_need_no_page_of_our_own(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    wanted = [j.wanted() for j in _tree_jobs(_tree_project(tmp_path))]
    # a free unused page: the folders are made, and the page's name is not touched (nothing of ours is on it)
    st, writes, _cat, refused = MS.plan_many(t, wanted)
    assert not refused and MS.page_parents(st)
    assert not _name_offsets(t) & set(writes)
    assert MS.OWN_CATEGORY not in MS.page_parents(st).values()

    # a game that uses that page (as a Stern update might): the folders are made all the same
    def taken(*_a, **_k):
        raise MS.MenuSettingError("the game lists its own ROW on that page")
    monkeypatch.setattr(MS, "own_page", taken)
    st2, writes2, _cat2, refused2 = MS.plan_many(t, wanted)
    assert not refused2 and MS.page_parents(st2) == MS.page_parents(st)
    assert not _name_offsets(t) & set(writes2)
