"""Simon (2026-12-15): more folders on the Service menu tab's map.

"Awhile back we talked about the 11 folder limit... how hard was that limit?" - it was PAD's own: Godzilla LE 1.16's 3
free pages and 8 a Write added to the game's page table. The game had no limit of its own there: 30 added pages (33
folders - 8 under Special Settings, 3 in each, a setting in each of those) were written to a card and proven in the
emulator, every folder listed and opened, its setting shown and a changed value kept. menu_settings.MAX_NEW_PAGES is
30 now, and the runtime names that many folders (pad_mode_runtime.c MSUB_PAGES).
"""
import json
import os
import re

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

from tests.test_svcmenu_sub_pages import _SRC, _elf, _log


def _msub_pages():
    return int(re.search(r"#define MSUB_PAGES\s+(\d+)", open(_SRC, encoding="utf-8").read()).group(1))


def _layout(tmp_path):
    """The layout proven in the emulator: Folder A..H under Special Settings, three folders in each, a setting each."""
    keys = [k for k in SM.TICK_KEYS if k in SM.STANDIN_OK and k != "edition"]
    keys += ["handicap", "colour_blind", "spoken_scores", "saved_progress", "video_modes"]
    keys = list(dict.fromkeys(k for k in keys if k in SM.STANDIN_OK))[:MS.MSET_MAX]
    assert len(keys) == 24
    pages = []
    for i, name in enumerate("ABCDEFGH"):
        pages.append({"id": name, "name": "Folder %s" % name, "keys": [], "under": "custom"})
        pages += [{"id": "%s%d" % (name, j + 1), "name": "Folder %s%d" % (name, j + 1), "keys": [keys[3 * i + j]],
                   "in": name} for j in range(3)]
    p = str(tmp_path / "proj")
    os.makedirs(p)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"service_menu": {"pages": pages}}, f)
    jobs = []
    for k in keys:                                   # each as the Write makes a placed setting with nothing behind it
        job = SM._placeholder(E, k, _log)
        job.KEY, job.placeholder = k, True
        jobs.append(job)
    return keys, SM.arrange(p, jobs)


def test_the_runtime_names_every_folder_a_write_can_make():
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    assert MS.MAX_NEW_PAGES == 30
    assert _msub_pages() >= MS.MAX_NEW_PAGES + len(MS.free_pages(t))     # 30 added + Godzilla 1.16's 3 free
    # PR #91 review: the library's newest builds have 2 to 4 free pages (4 on King Kong, Jurassic Park, Avengers,
    # Batman, D&D, Stranger Things, Star Wars ELG): 34 folders at most, every one of them named
    assert _msub_pages() >= MS.MAX_NEW_PAGES + 4


def test_thirty_three_folders(tmp_path):
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    keys, jobs = _layout(tmp_path)
    st, _writes, _cat, refused = MS.plan_many(t, [j.wanted() for j in jobs])
    assert not refused
    parents = MS.page_parents(st)
    assert len(parents) == 33 and len(MS.page_grow_of(st)[3]) == 30          # Special Settings + A..H + 24
    by = {s.key: s for s in st}
    assert by[keys[-1]].where.endswith("Special Settings > Folder H > Folder H3")
    names = [ln for ln in MS.pages_cfg_text(st).splitlines() if ln.startswith("pname\t")]
    assert 0 < len(names) <= _msub_pages()


def test_the_tab_offers_the_room():
    """The map's "N of M available": 30 added pages and the game's 3 free ones on Godzilla 1.16."""
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(_elf())
    tree = MS.page_tree(t)
    got = MS._page_entries(t)
    assert MS.page_count_word(t, tree[0], got[1])                           # the game's page count can be raised
    assert len(MS.free_pages(t)) + MS.MAX_NEW_PAGES == 33
