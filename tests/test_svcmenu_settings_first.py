"""Simon (2026-12-13): a folder's own settings are listed above the folders in it, on the machine as on the map.

"Notice how Audio Profile (which is a setting) is below the folders such as Music mode levels 1-3. Can we get some logic
in so that if a setting is above the settings that a "lower" folder has then that setting should appear above the
folder(s) in the service menu." The map draws a folder's own settings above the folders in it, but the game listed a
page's pages first. Its menu tree builder (Godzilla LE 1.16 0x1f6e00) lists a page's pages without bit 0x40 of their
entry's u16 at +18, then its rows, then the pages with the bit. Stock never sets it; proven in the emulator (Music Mode
and Audio Profile above both level folders, and between two; stepping, opening, BACK and a value change as before).
menu_settings.plan_pages sets the bit on each folder of ours inside a page that has rows of ours, and the preview lists
those folders after the rows.
"""
import struct

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

from tests.test_svcmenu_sub_pages import _elf, _project, _tree_jobs, _tree_project


def _plan(elf, p):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(elf)
    st, writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in _tree_jobs(p)])
    assert not refused
    return t, st, writes


def _flags(t, st, writes):
    """{page: its +18 word} as the game reads it (the grown copy when there is one, else the table with the writes)."""
    at, n = MS._page_entries(t)
    grow = MS.page_grow_of(st)
    if grow:
        _out, blob = MS.page_table_grow(t, writes, grow, 0x6ff000)
        return {pg: struct.unpack_from("<H", blob, 20 * pg + MS.AFTER_ROWS_OFF)[0] for pg in range(n + len(grow[3]))}
    data = bytearray(t.data)
    for off, b in writes.items():
        data[off:off + len(b)] = b
    return {pg: struct.unpack_from("<H", data, at + 20 * pg + MS.AFTER_ROWS_OFF)[0] for pg in range(n)}


def test_the_game_reads_the_bit():
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    assert MS.settings_first_ok(t, MS.page_tree(t))
    assert not MS.settings_first_ok(t, None)


def test_a_folder_in_a_folder_with_settings_comes_after_them(tmp_path):
    t, st, writes = _plan(_elf(), _tree_project(tmp_path))
    by = {s.key: s for s in st}
    players, coop, inner = by["handicap"].category, by["alt_avail"].category, by["image_set"].category
    parents = MS.page_parents(st)
    outer, special = parents[inner], parents[players]
    # Players holds Handicap and the Co-op folder: Co-op after Handicap. Outer and Special Settings hold folders only.
    assert MS.pages_after(st) == {coop}
    flags = _flags(t, st, writes)
    assert flags[coop] & MS.AFTER_ROWS_BIT
    for pg in (players, inner, outer, special):
        assert not flags[pg] & MS.AFTER_ROWS_BIT


def test_settings_on_machine_settings_come_before_its_folders(tmp_path):
    p = _project(tmp_path, {"service_menu": {
        "machine": ["music_mode"],
        "pages": [{"id": "a", "name": "Players", "keys": ["handicap"], "under": "machine"},
                  {"id": "b", "name": "Co-op", "keys": ["alt_avail", "alt_pick"], "under": "custom"},
                  {"id": "c", "name": "Extras", "keys": ["image_set"], "under": "adjust"}]}})
    t, st, writes = _plan(_elf(), p)
    by = {s.key: s for s in st}
    players, coop, extras = by["handicap"].category, by["alt_avail"].category, by["image_set"].category
    assert by["music_mode"].category == MS.page_parent(t, MS.OWN_CATEGORY)         # on Machine Settings itself
    special = MS.page_parents(st)[coop]
    # both folders under Machine Settings (Players and Special Settings) come after the setting on it; Co-op is in
    # Special Settings (no rows of its own) and Adjustments holds none
    assert MS.pages_after(st) == {players, special}
    flags = _flags(t, st, writes)
    assert flags[players] & MS.AFTER_ROWS_BIT and not flags[coop] & MS.AFTER_ROWS_BIT
    assert not flags[extras] & MS.AFTER_ROWS_BIT
    got = SM.pages(_elf(), [j.wanted() for j in _tree_jobs(p)])
    assert {x["name"]: x["after"] for x in got["machine_links"]} == {"Players": True, "Special Settings": True}
    assert [x["after"] for x in got["adjust_links"]] == [False]


def test_an_earlier_writes_mark_is_cleared(tmp_path):
    """A free page marked by an earlier Write loses the mark when the new layout does not need it."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = bytearray(_elf())
    t0 = AdjustmentTable(bytes(elf))
    at, n = MS._page_entries(t0)
    for pg in MS.free_pages(t0, MS.menu_table(t0)):
        o = at + 20 * pg + MS.AFTER_ROWS_OFF
        elf[o:o + 2] = struct.pack("<H", struct.unpack_from("<H", elf, o)[0] | MS.AFTER_ROWS_BIT)
    t, st, writes = _plan(bytes(elf), _tree_project(tmp_path))
    flags = _flags(t, st, writes)
    after = MS.pages_after(st)
    for pg in MS.page_parents(st):
        assert bool(flags[pg] & MS.AFTER_ROWS_BIT) == (pg in after)


def test_a_game_without_the_bit_keeps_folders_first(tmp_path, monkeypatch):
    monkeypatch.setattr(MS, "settings_first_ok", lambda table, tree: False)
    t, st, writes = _plan(_elf(), _tree_project(tmp_path))
    assert MS.pages_after(st) == set()
    flags = _flags(t, st, writes)
    assert not any(flags[pg] & MS.AFTER_ROWS_BIT for pg in MS.page_parents(st))


def test_the_preview_lists_the_folder_after_the_settings(tmp_path):
    got = SM.pages(_elf(), [j.wanted() for j in _tree_jobs(_tree_project(tmp_path))])
    sub = {x["name"]: x for x in got["pages"] if x.get("parent") is not None}
    assert [r["name"] if r.get("link") is not None else r["key"] for r in sub["Players"]["rows"]] == ["handicap", "Co-op"]
    assert [r["name"] if r.get("link") is not None else r["key"] for r in sub["Outer"]["rows"]] == ["Inner"]       # folders only: as before


def test_the_folders_help_names_them_in_the_same_order(tmp_path):
    t, st, writes = _plan(_elf(), _tree_project(tmp_path))
    by = {s.key: s for s in st}
    players = by["handicap"].category
    names = {pg: hp for pg, _l, _h, _nm, hp in next(s.pages[9][2] for s in st if MS.is_slot(s) and len(s.pages) > 9)}
    assert names[players].endswith(", Co-op") and not names[players].startswith("Co-op")
