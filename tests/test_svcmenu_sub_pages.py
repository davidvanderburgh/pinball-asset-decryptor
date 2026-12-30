"""Simon (2026-12-02): the settings on SUB-PAGES of Special Settings, a page for each kind of setting.

"When you change 1 to 2 the line below changes. the problem is is that the two do not appear to be be connected in any
way" - MORE SETTINGS turned one row into whichever setting a number picked. A Spike 2 game's spare rows cannot be added
to (three on Godzilla 1.16), but its menu has hidden pages that can be moved under Special Settings, and one row can be
listed on several pages. menu_settings.plan_pages moves them and lists the spare rows on each; the runtime reads the
open page off the menu's navigation stack and turns each row into that page's setting (pad_mode_runtime.c
"SUB-PAGES"). Proven in the emulator on Godzilla LE 1.16: Special Settings lists Co-op & Teams, Players, Game Extras and
EDITION; a value changed on one page stays its own when another page shows other settings on the same rows.
"""
from tests import stern_cards
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.join(os.path.dirname(__file__), "..")
_SRC = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _log(*a, **k):
    pass


def _elf():
    card = stern_cards.in_library(os.environ.get("PAD494_CARDS", r"D:\Pinball\images\Stern\spike2"),
                        "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    if not os.path.isfile(card):
        pytest.skip("no %s on this machine" % os.path.basename(card))
    from pinball_decryptor.plugins.stern.explorer import CardImage
    from pinball_decryptor.plugins.stern.mode_tryit import card_title
    game, _version, part = card_title(card)
    with CardImage(card) as img:
        return img.preview(part, "/%s/game" % game, cap=256 << 20)


def _rows(edition=True):
    jobs = [E._MusicModeMenu(2, ["Standard", "Custom"], _log)]
    if edition:
        jobs.append(E._EditionMenu(2, ["Ed 1", "Ed 2"], _log))
    for k, n, h, d in [(MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]:
        jobs.append(E._AltRowMenu(k, n, h, d, _log))
    jobs += [E._HandicapMenu(_log), E._ImageSetMenu(["Normal", "Dark"], _log)]
    return [j.wanted() for j in jobs]


def test_the_layout_is_a_page_for_each_kind():
    keys = ["music_mode", "alt_avail", "alt_pick", "handicap", "image_set"]
    got = MS.page_layout(keys, 2, 3)
    assert [p[0] for p in got] == ["Co-op & Teams", "Players", "Game Extras"]
    assert [p[2] for p in got] == [["alt_avail", "alt_pick"], ["handicap"], ["music_mode", "image_set"]]
    assert got[0][1] == "Modes Available, Style Selection"          # the help Custom Code shows names what is on it
    assert [p[0] for p in MS.page_layout(keys, 2, 2) or ()] == []    # 5 on 2 pages of 2: does not fit
    merged = MS.page_layout(keys, 3, 2)              # more kinds than pages: the small ones share a page, both named
    assert [p[0] for p in merged] == ["Co-op & Teams", "Players & Game Extras"]
    assert merged[1][2] == ["handicap", "music_mode", "image_set"]
    # Simon (2026-12-02): Boot Menu ticked beside the rest - Players and Boot Menu share, not "Settings 1..3"
    boot = MS.page_layout(keys + ["boot_show"], 2, 3)
    assert [p[0] for p in boot] == ["Co-op & Teams", "Players & Boot Menu", "Game Extras"]
    filled = MS.page_layout(["alt_avail", "handicap", "brightness", "boot_show", "music_mode"], 1, 5)
    assert len(filled) == 5
    tight = MS.page_layout(["alt_avail", "alt_style", "handicap", "colour_blind", "brightness", "boot_show"], 2, 3)
    assert [p[0] for p in tight] == ["Co-op & Teams", "Players", "Picture & Boot Menu"]
    big = MS.page_layout(["alt_avail", "alt_style", "alt_pick"], 2, 3)
    assert [p[0] for p in big] == ["Co-op & Teams 1", "Co-op & Teams 2"]


def test_each_turned_row_has_a_caption_of_its_own():
    """Two adjustments of one caption: FATAL error 249 (NVMigration: ADJUSTMENT hash is NOT UNIQUE) at every boot."""
    caps = [MS.SETTINGS[k][1] for k in MS.SLOT_KEYS]
    assert len(set(caps)) == len(caps)
    assert not set(caps) & {v[1] for k, v in MS.SETTINGS.items() if k not in MS.SLOT_KEYS}


def test_the_runtime_reads_the_table_and_the_stack():
    src = open(_SRC, encoding="utf-8").read()
    for word in ('"slot"', '"onpage"', '"pmenu"', '"pname"'):
        assert "str_eq(f[0], %s)" % word in src
    assert "#define MSET_N     72" in src and MS.MSET_MAX == 72                # PAD-2078: was 64
    assert "if (!pn->line) continue;" in src                 # a page the Write added is named where it was made
    page = src[src.index("static unsigned msub_page(void)"):]
    page = page[:page.index("\n}\n")]
    assert "MSUB_BUF - MSUB_ENTRY" in page and "cur - MSUB_ENTRY" in page and "!= msub_vptr" in page
    assert "hook((unsigned)msub_fn, msub_tree_seen)" in src
    assert "if (msub_slots) msub_step();" in src and "if (mset_sel) mset_step();" in src


def test_the_cfg_text():
    st = [MS.MenuSetting("page_slot_1", 35, "Setting 1", "", 2, 0x7a4e58, 7, 1, "", 1, 0,
                         pages=(0x71c8f8, 0x5e69e8, 63, 0x5ede24, 27, 4, 8, 12, 36,
                                (0x1f6e00, 332, ((7, 0x723328, 0x722e20, "Co-op & Teams", "Modes Available"),)))),
          MS.MenuSetting("alt_avail", 35, "Modes Available", CP.AVAIL_HELP, 4, MS.SHARED_BASE + 4, 7, 3, "", 0, 2,
                         (1,), pages=(7, 0)),
          MS.MenuSetting("handicap", 35, "Handicap", "On: ...", 2, MS.SHARED_BASE + 8, 7, 0, "", 0, 1,
                         (2,), pages=(7, 0))]
    text = MS.shared_cfg_text(st)
    assert "\nslot\t0\t0x007a4e58\t0x0071c8f8\t0x005e69e8\t63\t0x005ede24\t27\n" in text
    assert "\nonpage\t7\t0\t1\n" in text and "\npmenu\t0x001f6e00\t352\t368\t15\n" in text
    assert "\npname\t7\t0x00723328\t0x00722e20\tCo-op & Teams\tModes Available\n" in text
    assert "\noption\t1\talt_avail\t0\t3\t3\t2\tModes Available\t" in text
    assert "select\t" not in text
    assert not MS.is_shared(st[0]) and MS.is_shared(st[1]) and MS.is_slot(st[0])


def test_the_tab_numbers_the_engine_order_and_lists_the_pages():
    """service_menu.pages lists each sub-page, Special Settings links to them (Simon: the tab as the machine shows it)."""
    src = open(os.path.join(ROOT, "pinball_decryptor", "plugins", "stern", "service_menu.py"), encoding="utf-8").read()
    assert '"link": sp' in src and '"parent": dad' in src
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    assert "if (r.link) return" in js and "function LevelScreen" in js and "function MenuMap" in js   # Simon: back up a level, the map


def test_planned_on_godzilla_116():
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    assert MS.free_pages(t) == [7, 18, 19]
    assert MS.page_tree(t) == (0x1f6e00, 332)
    assert MS.page_count_word(t, 0x1f6e00, 37) == 0x5eef8c
    st, writes, cat, refused = MS.plan_many(t, _rows())
    assert not refused
    by = {s.key: s for s in st}
    # Simon (2026-12-03): EDITION is a shared setting on sub-pages, on Custom Code itself with no layout of the owner's
    assert by["edition"].category == MS.OWN_CATEGORY and by["edition"].pages == (MS.OWN_CATEGORY, 0)
    # Simon (2026-12-02): "Ideally in custom code we could do with more initial pages" - a page for each kind, the
    # fourth one added to the game's page table
    assert {by[k].category for k in ("alt_avail", "alt_pick")} == {7}
    assert by["handicap"].category == 18 and {by[k].category for k in ("music_mode", "image_set")} == {19}
    assert [s.key for s in st if MS.is_slot(s)] == ["page_slot_1", "page_slot_2"]   # EDITION keeps the third row
    at, _n = MS._page_entries(t)
    for page in (7, 18, 19):                                 # each page moved under Custom Code
        assert writes[at + 20 * page + 12] == struct.pack("<H", MS.OWN_CATEGORY)
    blob = MS.table_blob(cat, *st)
    recs = [struct.unpack_from("<3I", blob, n) for n in range(0, len(blob), 12)]
    ids = {s.id for s in st if MS.is_slot(s)}
    assert {(c, i) for c, k, i in recs if i in ids} == {(7, by["alt_avail"].id), (7, by["alt_pick"].id),
                                                        (18, by["handicap"].id), (19, by["music_mode"].id),
                                                        (19, by["image_set"].id),
                                                        (MS.OWN_CATEGORY, by["edition"].id)}   # 2026-12-03: shared
    menu = SM.pages(elf, _rows())
    home = next(p for p in menu["pages"] if p["category"] == MS.OWN_CATEGORY)
    assert [r["caption"] for r in home["rows"] if r.get("link")] == ["Co-op & Teams", "Players", "Game Extras"]
    subs = [p for p in menu["pages"] if p.get("parent")]
    assert [[r["key"] for r in p["rows"]] for p in subs] == [["alt_avail", "alt_pick"], ["handicap"],
                                                             ["music_mode", "image_set"]]
    assert MS.page_grow_of(st) is None                       # three kinds, three free pages: nothing added


def test_the_page_table_grows_for_more_kinds():
    """Proven in the emulator: the table copied with more entries, its six references and its count moved."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    rows = _rows() + [E._BootShowMenu(_log).wanted()]
    st, writes, cat, refused = MS.plan_many(t, rows)
    assert not refused
    by = {s.key: s for s in st}
    assert by["boot_show"].category == 19 and {by[k].category for k in ("music_mode", "image_set")} == {37}
    grow = MS.page_grow_of(st)
    at, n, count_va, new = grow[:4]
    assert (n, count_va) == (37, 0x5eef8c) and [(p, nm) for p, nm, *_r in new] == [(37, "Game Extras")]
    va = 0x6ff000
    g_writes, blob = MS.page_table_grow(t, writes, grow, va)
    assert len(blob) >= 20 * 38 and blob[:20 * 7] == elf[at:at + 20 * 7]
    assert struct.unpack_from("<H", blob, 20 * 7 + 12)[0] == MS.OWN_CATEGORY      # the free pages' moves carried
    # ... and their help on Custom Code (the game reads the copy: the runtime's pointers are the old table's)
    help_at = struct.unpack_from("<I", blob, 20 * 7 + 8)[0] - va
    assert blob[help_at:blob.index(bytes(1), help_at)] == b"Modes Available, Style Selection"
    e = struct.unpack_from("<IIIHHI", blob, 20 * 37)
    assert e[3] == MS.OWN_CATEGORY and e[0] == va + 20 * 38                      # its name line after the entries
    line = struct.unpack_from("<6I", blob, e[0] - va)
    assert line[5] == 0 and len(set(line[:5])) == 1
    name_at = line[0] - va
    assert blob[name_at:blob.index(b"\x00", name_at)] == b"Game Extras"
    assert g_writes[t._off(0x5eef8c)] == struct.pack("<I", 38)
    assert len([o for o in g_writes if o != t._off(0x5eef8c)]) == 12           # six movw and their movt


def test_without_edition_three_rows_a_page():
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    st, _w, _c, refused = MS.plan_many(t, _rows(edition=False))
    assert not refused and len([s for s in st if MS.is_slot(s)]) == 2     # the widest page has two


# ---- Simon (2026-12-02): "choose where things go on the service menu and be able to rename them within the character
# limits you define" - the owner's pages and names (service_menu "pages" / "names"), proven in the emulator -----------
def _project(tmp_path, data):
    import json
    p = str(tmp_path / "proj")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def test_pages_and_names_are_kept(tmp_path):
    p = _project(tmp_path, {})
    data = SM.load(p)
    data["pages"] = [{"name": "  My  Own\tPage, far too long a name ", "keys": ["handicap"], "under": "machine"}]
    data["names"] = {"alt_avail": "Who Plays", "edition": ""}
    SM.save(p, data)
    got = SM.load(p)
    assert got["pages"] == [{"name": "My Own Page, far too lon", "keys": ["handicap"], "under": "machine", "id": "p0"}]  # 24 at most
    assert got["names"] == {"alt_avail": "Who Plays"}                                    # empty: PAD's name


def test_the_owners_pages_come_first_in_their_order():
    share = [(k, 2, (), dict(o), 0) for k, o in (
        ("music_mode", {"page": (1, "Fun")}), ("alt_avail", {"page": (0, "Mine")}), ("handicap", {"page": (0, "Mine")}),
        ("image_set", {"page": (1, "Fun")}), ("boot_show", {}), ("alt_pick", {"page": (0, "Mine")}))]
    got = MS.owner_layout(share, 2, 8)
    assert [(n, k) for n, _h, k in got] == [("Mine", ["alt_avail", "handicap"]), ("Mine 2", ["alt_pick"]),
                                           ("Fun", ["music_mode", "image_set"]), ("Boot Menu", ["boot_show"])]
    assert MS.owner_layout(share, 2, 3) is None                                     # four pages do not fit three


def test_an_owners_name_keeps_its_star_and_its_room():
    assert MS.owner_caption("image_set", "Theme", 23) == "Theme (*)"
    assert MS.owner_caption("handicap", "A name much longer than the row", 23) == "A name much longer than"
    assert MS.owner_caption("handicap", "", 23) == "Handicap"


def test_the_write_follows_them(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {"pages": [{"name": "My Own Page", "keys": ["handicap"]}],
                                             "names": {"alt_avail": "Who Plays", "edition": "Version"}}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    assert [j.KEY for j in jobs][0] == "handicap"                                   # the owner's pages first
    st, _w, _c, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    # Simon (2026-12-02): what the owner placed nowhere has no row; since 2026-12-03 EDITION too, kept at its value
    assert not refused and MS.is_fixed(by_key(st, "edition"))
    by = {s.key: s for s in st}
    assert by["handicap"].where.endswith("> My Own Page") and by["alt_avail"].caption == "Who Plays"
    assert MS.is_fixed(by["alt_avail"]) and MS.is_fixed(by["music_mode"])
    text = MS.shared_cfg_text(st)
    assert "\tMy Own Page\tHandicap\n" in text and "\tWho Plays\t" in text


# ---- Simon (2026-12-02): "We need drag and drop ... anything to anywhere (within the limitations we have) So music mode
# should be placeable under custom code" - proven in the emulator (Music Mode on Custom Code, Edition on a page) --------
def test_settings_on_custom_code_and_edition_anywhere(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {
        "home": ["music_mode"],
        "pages": [{"name": "Fun", "keys": ["image_set", "edition", "handicap"]},
                  {"name": "Co-op", "keys": ["alt_avail", "alt_pick"]}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    st, _w, cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    by = {s.key: s for s in st}
    # Simon (2026-12-03): Special Settings is a folder - a setting once on it is in that folder, under Machine Settings
    special = by["music_mode"].category
    assert special != MS.OWN_CATEGORY and MS.page_parents(st)[special] == 3
    assert by["music_mode"].where == "Adjustments > Machine Settings > Special Settings"
    fun = by["image_set"].category
    assert by["edition"].category == fun == by["handicap"].category           # Edition on the owner's page
    # the page's records in the owner's order: Image Set, Edition, Handicap
    blob = MS.table_blob(cat, *st)
    recs = [struct.unpack_from("<3I", blob, n) for n in range(0, len(blob), 12)]
    on_fun = [i for c, k, i in recs if c == fun]
    assert on_fun == [by["image_set"].id, by["edition"].id, by["handicap"].id]
    text = MS.shared_cfg_text(st)
    assert "\nonpage\t15\t" not in text                                     # the unused page is left empty


def test_the_board_refuses_a_full_box(tmp_path):
    """svcmenu.set_layout: a box takes rows_a_page settings, EDITION besides where it is a row of the game's own (the
    layout's rows_ed below rows_no_ed); Simon (2026-12-03): on a game with sub-pages it counts like any setting."""
    from pinball_decryptor.webui.tabs import svcmenu
    p = _project(tmp_path, {})
    saved = []

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.state = {"layout": {"rows_a_page": 2, "rows_ed": 2, "rows_no_ed": 3}}

        def _project(self):
            return p

        def get(self, key, default=None):
            return self.state.get(key, default)

        def _save(self, project, data, what):
            saved.append(data)
    tab = Tab()
    assert tab.set_layout(["music_mode", "edition", "handicap"], [{"name": "A", "keys": ["alt_avail"]}]) is True
    assert saved[-1]["home"] == ["music_mode", "edition", "handicap"] and saved[-1]["pages"][0]["name"] == "A"
    # PAD-1863: a folder holds rows_ed with EDITION in the menu and rows_no_ed without it, as the map counts them -
    # not rows_a_page, which is measured with EDITION as the card has it now
    assert tab.set_layout(["edition"], [{"name": "A", "keys": ["alt_avail", "alt_pick", "handicap"]}]) is False
    assert len(saved) == 1
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail", "alt_pick", "handicap"]}]) is True
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail", "alt_pick", "handicap", "music_mode"]}]) is False
    assert len(saved) == 2
    tab.state = {"layout": {"rows_a_page": 3, "rows_ed": 2, "rows_no_ed": 3}}       # measured without EDITION
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail", "alt_pick", "handicap"], "under": "machine"},
                               {"name": "B", "keys": ["edition"]}]) is False
    tab.state = {"layout": {"rows_a_page": 2}}                                     # an older layout: rows_a_page
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail", "alt_pick", "handicap"]}]) is False
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail", "alt_pick"]}]) is True
    tab.state = {"layout": {"rows_a_page": 2, "rows_ed": 2, "rows_no_ed": 2}}       # sub-pages: EDITION counts
    assert tab.set_layout(["music_mode", "edition", "handicap"], []) is False
    assert tab.set_layout(["music_mode", "edition"], []) is True


# ---- Simon (2026-12-02): "Can we put new items ABOVE custom code in the tree?" - proven in the emulator on Godzilla LE
# 1.16: a page under Adjustments and one under Machine Settings listed and opened, a setting straight on Machine
# Settings shown with its value; a setting straight on the Adjustments list is not shown by the game (not offered) ------
def test_pages_under_machine_settings_and_adjustments(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {
        "machine": ["music_mode"],
        "pages": [{"name": "Players", "keys": ["handicap", "edition"], "under": "machine"},
                  {"name": "Co-op", "keys": ["alt_avail", "alt_pick"], "under": "adjust"},
                  {"name": "Pictures", "keys": ["image_set"]}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    st, writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    by = {s.key: s for s in st}
    machine = MS.page_parent(t, MS.OWN_CATEGORY)
    assert machine == 3 and MS.page_parent(t, 3) == 0
    assert by["music_mode"].category == 3 and by["music_mode"].where == "Adjustments > Machine Settings"
    players, coop, pics = by["handicap"].category, by["alt_avail"].category, by["image_set"].category
    assert by["edition"].category == players
    parents = MS.page_parents(st)
    special = parents[pics]
    assert parents == {players: 3, coop: 0, pics: special, special: 3}       # Special Settings: a folder
    assert by["handicap"].where == "Adjustments > Machine Settings > Players"
    assert by["alt_avail"].where == "Adjustments > Co-op"
    assert by["image_set"].where == "Adjustments > Machine Settings > Special Settings > Pictures"
    at, _n = MS._page_entries(t)
    for page, dad in parents.items():                   # the free pages moved under their parents
        if page < 37:
            assert writes[at + 20 * page + 12] == struct.pack("<H", dad)
    text = MS.shared_cfg_text(st)
    assert "\nonpage\t3\t0\t" in text                   # Machine Settings' own row turned as a sub-page's is


def test_the_preview_lists_them(tmp_path):
    elf = _elf()
    p = _project(tmp_path, {"service_menu": {
        "machine": ["music_mode"],
        "pages": [{"name": "Players", "keys": ["handicap"], "under": "machine"},
                  {"name": "Co-op", "keys": ["alt_avail", "alt_pick"], "under": "adjust"},
                  {"name": "Pictures", "keys": ["image_set"]}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    got = SM.pages(elf, [j.wanted() for j in jobs])
    assert [x["name"] for x in got["machine_links"]] == ["Special Settings", "Players"]
    assert [x["name"] for x in got["adjust_links"]] == ["Co-op"]
    assert [r["key"] for r in got["machine_rows"]] == ["music_mode"]
    cc = next(x for x in got["pages"] if x["name"] == "Special Settings")
    assert [r["name"] for r in cc["rows"] if r.get("link")] == ["Pictures"]
    sub = {x["name"]: x for x in got["pages"] if x.get("parent") is not None}
    assert sub["Co-op"]["under"] == "adjust" and sub["Co-op"]["path"] == "Adjustments > Co-op"
    assert sub["Players"]["under"] == "machine"


def test_the_board_keeps_where_pages_hang(tmp_path):
    from pinball_decryptor.webui.tabs import svcmenu
    p = _project(tmp_path, {})
    saved = []

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.state = {"layout": {"rows_a_page": 2}}

        def _project(self):
            return p

        def get(self, key, default=None):
            return self.state.get(key, default)

        def _save(self, project, data, what):
            saved.append(data)
            SM.save(project, data)
    tab = Tab()
    assert tab.set_layout([], [{"name": "A", "keys": ["alt_avail"], "under": "adjust"},
                               {"name": "B", "keys": ["handicap"], "under": "nowhere"}], ["music_mode"]) is True
    got = SM.load(p)
    assert got["machine"] == ["music_mode"]
    assert [(x["name"], x["under"], x.get("in")) for x in got["pages"]] == [
        ("Special Settings", "machine", None), ("A", "adjust", None), ("B", "machine", SM.SPECIAL_ID)]
    assert tab.set_layout([], [], ["music_mode", "handicap", "image_set"]) is False      # Machine Settings full


def test_added_pages_hang_where_the_owner_put_them(tmp_path):
    """More pages than the game has spare: the grown table's new entries carry their parents too."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {"pages": [
        {"name": "A", "keys": ["alt_avail"]}, {"name": "B", "keys": ["alt_pick"], "under": "machine"},
        {"name": "C", "keys": ["handicap"], "under": "adjust"}, {"name": "D", "keys": ["image_set"], "under": "machine"},
        {"name": "E", "keys": ["music_mode"], "under": "adjust"}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    st, writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    grow = MS.page_grow_of(st)
    new = grow[3]
    # Machine Settings' folders take new numbers, above the game's own pages under it (round 1 of Simon's checks)
    assert {n[1] for n in new if n[3] == 3} == {"B", "D", "Special Settings"}
    va = 0x6ff000
    _g, blob = MS.page_table_grow(t, writes, grow, va)
    assert [struct.unpack_from("<H", blob, 20 * pg + 12)[0] for pg, *_r in new] == [n[3] for n in new]
    parents = MS.page_parents(st)
    special = next(n[0] for n in new if n[1] == "Special Settings")
    assert sorted(parents.values()) == sorted([0, 0, 3, 3, 3, special])        # A sits in Special Settings
    for pg, dad in parents.items():                     # the free pages' moves are in the copy as well
        assert struct.unpack_from("<H", blob, 20 * pg + 12)[0] == dad


def test_an_empty_page_stays_on_the_map(tmp_path):
    """Simon (2026-12-02: "we do need to be able to create a new empty parent"): an empty page is kept (not on the card)."""
    from pinball_decryptor.webui.tabs import svcmenu
    p = _project(tmp_path, {"service_menu": {"pages": [
        {"name": "Fun", "keys": ["handicap", "gone"]}, {"name": "New Page 3", "keys": [], "under": "machine"}]}})

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            pass

        def get(self, key, default=None):
            return [{"key": "handicap", "name": "Handicap", "on": True}, {"key": "image_set", "name": "Image Set", "on": True},
                    {"key": "music_mode", "name": "Music Mode", "on": False}] if key == "settings" else default
    menu = {"sub_pages": True, "machine_rows": [], "pages": [
        {"category": 15, "name": "Special Settings", "rows": []},
        {"category": 18, "name": "Fun", "parent": 15, "under": "custom", "rows": [{"key": "handicap", "ours": True}]},
        {"category": 19, "name": "Game Extras", "parent": 15, "under": "custom",
         "rows": [{"key": "image_set", "ours": True}]}]}
    lay = Tab()._layout(p, menu)
    assert [(x["name"], x["under"], x["keys"], x.get("in")) for x in lay["pages"]] == [
        ("Special Settings", "machine", [], None), ("Fun", "machine", ["handicap"], SM.SPECIAL_ID),
        ("New Page 3", "machine", [], None)]
    # Simon (2026-12-02: "a pool of settings on the right"): a ticked setting placed nowhere waits in the pool
    assert lay["pool"] == ["image_set"] and lay["unused"] == ["music_mode"]       # switched off: "Not used"


# ---- Simon (2026-12-02): "I want ONE more folder level allowable" - a folder in a folder ---------------------------
def _tree_project(tmp_path):
    return _project(tmp_path, {"service_menu": {
        "pages": [{"id": "a", "name": "Players", "keys": ["handicap"]},
                  {"id": "b", "name": "Co-op", "keys": ["alt_avail", "alt_pick"], "in": "a"},
                  {"id": "c", "name": "Outer", "keys": [], "under": "machine"},
                  {"id": "d", "name": "Inner", "keys": ["image_set"], "in": "c"},
                  {"id": "e", "name": "Nothing", "keys": [], "in": "c"}]}})


def _tree_jobs(p):
    return SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])


def test_a_folder_in_a_folder(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    st, writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in _tree_jobs(_tree_project(tmp_path))])
    assert not refused
    by = {s.key: s for s in st}
    players, coop, inner = by["handicap"].category, by["alt_avail"].category, by["image_set"].category
    parents = MS.page_parents(st)
    outer = parents[inner]
    special = parents[players]
    assert parents[special] == 3 and parents[outer] == 3 and outer != special and parents[coop] == players
    assert len(parents) == 5     # "Nothing" (empty) is not made; "Outer" and Special Settings (folders only) are
    assert by["alt_avail"].where == "Adjustments > Machine Settings > Special Settings > Players > Co-op"
    assert by["image_set"].where == "Adjustments > Machine Settings > Outer > Inner"
    assert MS.is_fixed(by["music_mode"])                # placed nowhere: no row, its value kept
    names = {pg: (nm, hp) for pg, _l, _h, nm, hp in next(s.pages[9][2] for s in st if MS.is_slot(s) and len(s.pages) > 9)}
    assert names[outer] == ("Outer", "Inner")           # a folder of folders' help names them
    at, _n = MS._page_entries(t)
    for page, dad in parents.items():
        if page < 37:
            assert writes[at + 20 * page + 12] == struct.pack("<H", dad)


def test_the_preview_opens_a_folder_in_a_folder(tmp_path):
    got = SM.pages(_elf(), [j.wanted() for j in _tree_jobs(_tree_project(tmp_path))])
    sub = {x["name"]: x for x in got["pages"] if x.get("parent") is not None}
    assert [r["name"] for r in sub["Players"]["rows"] if r.get("link")] == ["Co-op"]     # its folders first
    assert [r["key"] for r in sub["Players"]["rows"] if not r.get("link")] == ["handicap"]
    assert sub["Co-op"]["parent"] == sub["Players"]["category"] and sub["Co-op"]["under"] == "machine"
    assert sub["Co-op"]["path"].endswith("> Special Settings > Players > Co-op")
    assert sub["Inner"]["under"] == "machine" and [x["name"] for x in got["machine_links"]] == ["Special Settings", "Outer"]


def test_three_folder_levels_are_kept(tmp_path):
    from pinball_decryptor.webui.tabs import svcmenu
    p = _project(tmp_path, {})

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.state = {"layout": {"rows_a_page": 2}}

        def _project(self):
            return p

        def get(self, key, default=None):
            return self.state.get(key, default)

        def _save(self, project, data, what):
            SM.save(project, data)
    tab = Tab()
    # Simon (2026-12-03): three folder levels
    deep = [{"id": "a", "name": "A", "keys": [], "under": "machine"}, {"id": "b", "name": "B", "keys": [], "in": "a"},
            {"id": "c", "name": "C", "keys": [], "in": "b"}, {"id": "d", "name": "D", "keys": ["handicap"], "in": "c"}]
    assert tab.set_layout([], deep, []) is False                                       # four deep: refused
    assert tab.set_layout([], deep[:3] + [{"id": "d", "name": "D", "keys": ["handicap"], "in": "b"}], []) is True
    got = SM.load(p)["pages"]
    assert [(x["id"], x.get("in")) for x in got] == [("a", None), ("b", "a"), ("c", "b"), ("d", "b")]
    # a sidecar saying four deep is read three deep: the deepest comes out (into a Special Settings folder, having no
    # parent of its own)
    SM.save(p, {"pages": deep})
    assert [(x["id"], x.get("in")) for x in SM.load(p)["pages"]] == [
        (SM.SPECIAL_ID, None), ("a", None), ("b", "a"), ("c", "b"), ("d", SM.SPECIAL_ID)]


# ---- Simon (2026-12-02): "click in a settings box to choose a value to set the setting at by default. If the setting is
# put in the service menu it will inherit that setting. If they don't it will ALWAYS have that setting" ---------------
def test_chosen_values_and_settings_with_no_row(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {
        "pages": [{"id": "a", "name": "Players", "keys": ["handicap", "alt_avail"]}],
        "values": {"handicap": 2, "image_set": 2, "alt_pick": 7, "edition": 2}}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log)]
                      + [E._AltRowMenu(k, n, h, d, _log) for k, n, h, d in [
                          (MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4), (MS.ALT_PICK, 2, CP.PICK_HELP, 2)]]
                      + [E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    st, _w, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    by = {s.key: s for s in st}
    assert by["handicap"].default == 1                  # On (Off/On counts from 0): the row starts at the value chosen
    assert MS.is_fixed(by["image_set"]) and by["image_set"].default == 2 and by["image_set"].where.endswith("always D")
    assert MS.is_fixed(by["music_mode"]) and by["alt_pick"].default == 1      # a value it does not have: its own
    assert MS.is_fixed(by["edition"]) and by["edition"].default == 2         # 2026-12-03: EDITION fixed too
    text = MS.shared_cfg_text(st)
    k = by["image_set"].shared[0]
    assert "\noption\t%d\timage_set\t2\t2\t2\t" % k in text                  # its one value: a kept one is not read
    assert "\tonpage\t" not in text and "\nonpage\t%d\t" % by["handicap"].category in text
    assert not [ln for ln in text.splitlines() if ln.startswith("onpage") and ln.endswith("\t%d" % k)]
    got = SM.pages(elf, [j.wanted() for j in jobs])
    assert set(got["fixed"]) == {"image_set", "music_mode", "alt_pick", "edition"}
    assert not [r for pg in got["pages"] for r in pg["rows"] if r.get("key") in got["fixed"]]


# ---- Simon (2026-12-02): "Come up with good groupings, good folder names ... we will make a 'default' (automatic)" ----
def test_the_default_layout():
    every = ["music_mode", "edition", "alt_avail", "alt_style", "alt_pick", "online_coop", "handicap", "colour_blind",
             "spoken_scores", "image_set", "saved_progress", "video_modes", "boot_show", "boot_timer", "boot_flip"]
    got = SM.default_layout(every, 2)
    assert got["home"] == [] and got["machine"] == []
    names = {p["name"]: p for p in got["pages"]}
    assert names["Special Settings"]["keys"] == ["edition"] and names["Special Settings"]["under"] == "machine"
    assert names["Co-op & Teams"]["in"] == SM.SPECIAL_ID                 # Simon (2026-12-03): a folder like the others
    assert names["Co-op Options"]["in"] == names["Co-op & Teams"]["id"] and names["Flipper"]["in"] == names["Boot Menu"]["id"]
    assert all(len(p["keys"]) <= 2 for p in got["pages"])
    assert sorted(k for p in got["pages"] for k in p["keys"]) == sorted(every)     # each once
    assert len(got["pages"]) <= 11                       # Godzilla 1.16: 3 free pages and 8 added
    # a folder with nothing switched on is left out; one setting short of a folder needs no sub-folder
    small = SM.default_layout(["handicap", "image_set"], 2)
    assert [(p["name"], p["keys"]) for p in small["pages"]] == [("Special Settings", []), ("Look & Sound", ["image_set"]),
                                                                 ("Players", ["handicap"])]
    # one row a folder: the rest go on "<name> 2" in the folder; a setting it does not know goes on Other Settings
    one = SM.default_layout(["image_set", "music_mode", "new_thing"], 1)
    assert [(p["name"], p["keys"], p.get("in")) for p in one["pages"]] == [
        ("Special Settings", [], None), ("Look & Sound", ["image_set"], SM.SPECIAL_ID),
        ("Look & Sound 2", ["music_mode"], "d0"), ("Other Settings", ["new_thing"], SM.SPECIAL_ID)]


def test_three_a_folder_when_edition_is_not_written(tmp_path):
    """Simon (2026-12-02): "surely if we don't use edition then we can have 3?" - EDITION in the Settings panel (not
    written) frees its row, as when it is not used at all."""
    elf = _elf()
    p = _project(tmp_path, {"service_menu": {"pages": [{"id": "a", "name": "Three", "keys": ["handicap", "image_set",
                                                                                        "music_mode"]}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log),
                          E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)])
    rows = [j.wanted() for j in jobs]
    assert SM.pages(elf, rows)["rows_a_page"] == 3
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    st, _w, _c, refused = MS.plan_many(AdjustmentTable(elf), rows)
    by = {s.key: s for s in st}
    assert not refused and MS.is_fixed(by["edition"])
    assert len({by[k].category for k in ("handicap", "image_set", "music_mode")}) == 1
    assert len([s for s in st if MS.is_slot(s)]) == 3


def test_what_edition_costs_is_told(tmp_path):
    """Simon (2026-12-02): "tell the user that Edition will remove the facility to have 3 options" - the tab knows a
    folder's settings with EDITION in the menu and without it (Godzilla 1.16: 2 and 3)."""
    elf = _elf()
    jobs = [E._MusicModeMenu(2, ["A", "B"], _log), E._EditionMenu(2, ["E1", "E2"], _log), E._HandicapMenu(_log),
            E._ImageSetMenu(["N", "D"], _log)]
    got = SM.pages(elf, [j.wanted() for j in jobs])
    # Simon (2026-12-03): on sub-pages EDITION costs no row of its own any more - 3 a folder either way
    assert (got["rows_ed"], got["rows_no_ed"]) == (3, 3)
    from pinball_decryptor.webui.tabs import svcmenu
    assert "Multi-boot" in dict((k, t) for k, _n, t in svcmenu.SETTINGS)["edition"]
    assert "(Name the editions...)" in dict((k, t) for k, _n, t in svcmenu.SETTINGS)["edition"]


# ---- Simon (2026-12-02): "do a decent amount of tests in the emulator" - what the emulator rounds found ------------
def test_a_folder_under_machine_settings_lists_after_the_games_own(tmp_path):
    """Round 1: a folder under Machine Settings numbered 7 listed above Machine Operation (8) - the menu lists a page's
    pages by number. Each folder now takes a number above the game's own pages under its parent."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    p = _project(tmp_path, {"service_menu": {"pages": [
        {"id": "m", "name": "Machine Folder", "keys": ["handicap"], "under": "machine"},
        {"id": "a", "name": "A", "keys": ["image_set"]}, {"id": "b", "name": "B", "keys": ["music_mode"]},
        {"id": "m2", "name": "Machine Two", "keys": ["alt_avail"], "under": "machine"}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._HandicapMenu(_log), E._ImageSetMenu(["N", "D"], _log)]
                      + [E._AltRowMenu(MS.ALT_AVAIL, 4, CP.AVAIL_HELP, 4, _log)])
    st, _w, _c, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    by = {s.key: s for s in st}
    at, n = MS._page_entries(t)
    under_ms = [c for c in range(n) if MS.page_parent(t, c) == 3 and c not in MS.free_pages(t)]
    assert by["handicap"].category > max(under_ms) and by["alt_avail"].category > by["handicap"].category
    assert by["image_set"].category < by["music_mode"].category          # Custom Code's in the owner's order


def test_online_coop_placed_before_it_is_set_up_is_a_placeholder(tmp_path):
    """Round 1: ONLINE CO-OP in a folder with online co-op not set up was not written, so its folder vanished."""
    p = _project(tmp_path, {"service_menu": {"on": ["online_coop"]}})
    got = SM.placeholder_jobs(p, set(), _log)
    assert [(j.KEY, j.placeholder, j.wanted()[2]) for j in got] == [("online_coop", True, ())]
    assert SM.placeholder_jobs(p, {"online_coop"}, _log) == []


def by_key(st, key):
    return next(x for x in st if x.key == key)


def test_the_page_table_is_not_grown_without_its_references(monkeypatch):
    """PR #62 review: a count raised over the old table would run the menu off its end, so no reference found to move
    is a refusal (the Write then leaves the rows sharing as before)."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    st, writes, _cat, _refused = MS.plan_many(t, _rows() + [E._BootShowMenu(_log).wanted()])
    grow = MS.page_grow_of(st)
    monkeypatch.setattr(MS, "_movw_movt", lambda *a, **k: [])
    with pytest.raises(MS.MenuSettingError):
        MS.page_table_grow(t, writes, grow, 0x6ff000)



def _overflow(t, monkeypatch, n, free=None, new=None):
    """PAD-1861: *n* Off/On settings of ours on Godzilla 1.16 - its own and test ones past them."""
    real = [k for k in MS.SETTINGS if k not in MS.SLOT_KEYS and k not in (MS.MORE_SELECT, MS.MORE_VALUE)]
    extra = {"test_%d" % i: (None, "TEST %d" % i, "Test %d" % i, MS.OWN_CATEGORY) for i in range(48)}
    monkeypatch.setattr(MS, "SETTINGS", {**MS.SETTINGS, **extra})
    if free is not None:
        orig = MS.free_pages
        monkeypatch.setattr(MS, "free_pages", lambda *a, **k: orig(*a, **k)[:free])
    if new is not None:
        monkeypatch.setattr(MS, "MAX_NEW_PAGES", new)
    rows = [(k, 2, ["Off", "On"], {"onoff": True}) for k in (real + sorted(extra))[:n]]
    st, _w, _c, refused = MS.plan_many(t, rows)
    on_pages = [s.key for s in st if s.pages and s.pages[0] is not None and not MS.is_slot(s)]
    shared = [s.key for s in st if MS.is_shared(s) and not s.pages]
    return [r[0] for r in rows], on_pages, shared, refused


def test_settings_past_the_room_are_the_only_ones_left_off(monkeypatch):
    """PAD-1861: one setting past the sub-pages' room (the runtime keeps 24) used to drop them all - three on the spare
    rows, the rest refused (40 gave 37). Now the ones that fit stay on the sub-pages and only the last are left off."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    keys, on_pages, shared, refused = _overflow(t, monkeypatch, MS.MSET_MAX + 16)
    assert len(on_pages) == MS.MSET_MAX and not shared
    assert sorted(refused) == sorted(keys[MS.MSET_MAX:])                # the last ones, in the order wanted
    assert all(v.startswith(MS.ROOM_REFUSAL) for v in refused.values())
    keys, on_pages, _s, refused = _overflow(t, monkeypatch, MS.MSET_MAX + 1)
    assert len(on_pages) == MS.MSET_MAX and list(refused) == [keys[-1]]
    # the card is the one the settings that fit make on their own: the same writes and the same table for the runtime
    rows = [(k, 2, ["Off", "On"], {"onoff": True}) for k in keys]
    big, fit = MS.plan_many(t, rows), MS.plan_many(t, rows[:MS.MSET_MAX])
    assert big[1] == fit[1] and MS.pages_cfg_text(big[0]) == MS.pages_cfg_text(fit[0]) != ""
    assert [s.key for s in big[0]] == [s.key for s in fit[0]]


def test_the_page_room_leaves_off_only_what_does_not_fit(monkeypatch):
    """Godzilla 1.16 with no pages added: three free pages of three rows and EDITION on Special Settings itself."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    keys, on_pages, shared, refused = _overflow(t, monkeypatch, MS.MAX_SHARED + 7, new=0)
    assert len(on_pages) == 10 and not shared and sorted(refused) == sorted(keys[10:])


def test_more_settings_still_wins_when_it_holds_them_all(monkeypatch):
    """A game whose pages hold fewer than More Settings (one free page): six settings all share its two rows, as before;
    twenty (past More Settings' sixteen) keep the four the pages hold rather than three rows of their own."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    _k, on_pages, shared, refused = _overflow(t, monkeypatch, 6, free=1, new=0)
    assert not on_pages and len(shared) == 5 and not refused                # EDITION keeps a row of its own
    _k, on_pages, shared, refused = _overflow(t, monkeypatch, MS.MAX_SHARED + 4, free=1, new=0)
    assert len(on_pages) == 4 and not shared and len(refused) == MS.MAX_SHARED


def test_a_folder_whose_third_setting_is_the_flipper_seconds(tmp_path):
    """Simon (2026-12-05, a Heisei project): "the Custom Code folder is not storing the name" - the card got one flat
    Special Settings page. BOOT MENU VIA FLIPPER was the only setting third in any folder; its every-second values (121)
    went on the spare row itself, more than a row may offer, and the whole layout was refused."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    p = _project(tmp_path, {"service_menu": {"on": ["boot_show", "boot_timer", "boot_flip"], "pages": [
        {"id": "cc", "name": "Custom Code", "keys": [], "under": "machine"},
        {"id": "look", "name": "Look & Sound", "keys": ["music_mode", "image_set"], "in": "cc"},
        {"id": "boot", "name": "Boot Menu", "keys": ["boot_show", "boot_timer", "boot_flip"], "in": "cc"}]}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._ImageSetMenu(["N", "D"], _log),
                          E._BootShowMenu(_log), E._BootTimerMenu(_log), E._BootFlipMenu(_log)])
    st, _writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    by = {s.key: s for s in st}
    assert by["boot_flip"].where == "Adjustments > Machine Settings > Custom Code > Boot Menu"
    assert by["music_mode"].where == "Adjustments > Machine Settings > Custom Code > Look & Sound"
    assert all(s.values <= MS.VALUES_CEILING for s in st if MS.is_slot(s))


def test_a_program_an_earlier_write_gave_folders_gets_them_again():
    """Simon (2026-12-05, a card written from a card PAD gave folders): the earlier Write moved the page table into
    the extension segment, so a second Write found no page tree and refused every folder ("no spare setting left").
    menu_settings.ungrown undoes that Write's folders and the plan starts from the game's own menu."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    rows = _rows() + [E._BootShowMenu(_log).wanted()]
    st, writes, cat, refused = MS.plan_many(t, rows)
    grow = MS.page_grow_of(st)
    assert grow is not None and not refused
    raw = bytearray(elf)
    seg_va, at_off, _gap = E._append_extension_segment(raw, 1 << 16, 4)
    raw = bytearray(raw)
    if len(raw) < at_off + (1 << 16):
        raw += bytes(at_off + (1 << 16) - len(raw))
    g_writes, blob = MS.page_table_grow(t, writes, grow, seg_va)
    for off, b in list(writes.items()) + list(g_writes.items()):
        raw[off:off + len(b)] = b
    raw[at_off:at_off + len(blob)] = blob
    grown = AdjustmentTable(bytes(raw))
    assert MS.page_tree(grown) is None                     # what the second Write met
    back, undo = MS.ungrown(grown)
    assert undo and MS.page_tree(back) == MS.page_tree(t)
    assert MS.free_pages(back) == MS.free_pages(t)
    at, n = MS._page_entries(back)
    assert struct.unpack_from("<I", back.data, back._off(0x5eef8c))[0] == n == 37
    st2, _w2, _c2, refused2 = MS.plan_many(grown, rows)
    assert not refused2 and {s.key for s in st2} >= {s.key for s in st}
    # ...and the Write places the grown table from the program as undone (engine _MenuJobs.plan): found on the round
    # trip, "no reference to the page table to move" when it looked at the program as the earlier Write left it
    grow2 = MS.page_grow_of(st2)
    if grow2 is not None:
        undone = bytearray(raw)
        for off, b in _w2.items():
            undone[off:off + len(b)] = b
        g2, _blob2 = MS.page_table_grow(AdjustmentTable(bytes(undone)), _w2, grow2, seg_va + 0x8000)
        assert g2


def test_folders_inside_a_folder_an_earlier_write_made_are_undone_too(tmp_path):
    """PR #69 review (a round trip: Write, settings back, Write again): Flipper inside Boot Menu is a free page
    under a free page; undoing only the pages straight under Special Settings left the inner ones taken, so every later
    Write of the card grew more pages than the first and the game's free pages ran out."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    elf = _elf()
    t = AdjustmentTable(elf)
    keys = ["music_mode", "image_set", "boot_show", "boot_timer", "boot_flip"]
    pages = SM.default_layout(keys, 3)["pages"]           # Special Settings > Boot Menu > Flipper
    assert any(pg.get("in") not in (None, "special") for pg in pages)
    p = _project(tmp_path, {"service_menu": {"on": ["boot_show", "boot_timer", "boot_flip"], "pages": pages}})
    jobs = SM.arrange(p, [E._MusicModeMenu(2, ["A", "B"], _log), E._ImageSetMenu(["N", "D"], _log),
                          E._BootShowMenu(_log), E._BootTimerMenu(_log), E._BootFlipMenu(_log)])
    st, writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    raw = bytearray(elf)
    seg_va, at_off, _gap = E._append_extension_segment(raw, 1 << 16, 4)
    raw = bytearray(raw)
    if len(raw) < at_off + (1 << 16):
        raw += bytes(at_off + (1 << 16) - len(raw))
    g_writes = {}
    grow = MS.page_grow_of(st)
    if grow is not None:
        g_writes, blob = MS.page_table_grow(t, writes, grow, seg_va)
        raw[at_off:at_off + len(blob)] = blob
    for off, b in list(writes.items()) + list(g_writes.items()):
        raw[off:off + len(b)] = b
    grown = AdjustmentTable(bytes(raw))
    assert MS.free_pages(grown) != MS.free_pages(t)              # the Write took nested free pages
    back, undo = MS.ungrown(grown)
    assert undo and MS.free_pages(back) == MS.free_pages(t)
    at, n = MS._page_entries(back)
    t_at, t_n = MS._page_entries(t)
    parent = lambda tab, a, i: struct.unpack_from("<H", tab.data, a + 20 * i + 12)[0]   # noqa: E731
    assert n == t_n and [parent(back, at, i) for i in range(n)] == [parent(t, t_at, i) for i in range(n)]
