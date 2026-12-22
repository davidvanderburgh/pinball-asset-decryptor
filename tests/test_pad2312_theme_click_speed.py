"""PAD-2312 (DoomWalrus666): "I cannot seem to preview any of the scenes on theme 2 it feels completely unresponsive".

Each of a theme's pictures was looked up with a copy of the whole settings file, four times over, for every click on
the Scenes tab: 17 s a click with 300 pictures. The work is counted here, not timed.
"""
import pytest

from pinball_decryptor.core import colour_profile as cp
from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import scene_edit, scene_render, scene_variants as SV
from tests.webui_harness import web_app

pytest.importorskip("numpy")
PIL = pytest.importorskip("PIL.Image")

N = 40


@pytest.fixture
def project(tmp_path):
    from tests.test_gui_scene_editor import _seed
    folder = tmp_path / "proj"
    _seed(folder)
    p = str(folder)
    SV.set_themes_on(p, True)
    assert SV.add_set(p, "70th") == 2
    mine = tmp_path / "mine.png"
    PIL.new("RGB", (8, 8), (9, 9, 9)).save(mine)
    side = staged_changes.load(p)
    rels = ["images/scene_textures/radimg_%d.png" % i for i in range(N)]
    raw = side[SV.STAGED_KEY]
    raw["images"] = {"2": {r: str(mine) for r in rels[:-1]}}
    raw["keep"] = {"2": rels[:3]}
    raw["scenes"] = {"/g/other/scene.radium": {"2": {"edits": [{"op": "move", "node": 5, "dx": 3, "dy": 4}]}}}
    side[cp.IMAGE_SLOTS_KEY] = {"@2:" + rels[1]: True, "@2:" + rels[-1]: True}
    staged_changes.save(p, side)
    return p, rels, str(mine)


def _count(monkeypatch, mod, name):
    calls, real = [], getattr(mod, name)
    monkeypatch.setattr(mod, name, lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    return calls


def test_a_themes_pictures_never_copy_the_settings_file(project, monkeypatch):
    p, rels, mine = project
    loads = _count(monkeypatch, staged_changes, "load")
    got = SV.theme_pictures(p, 2)
    for rel in rels:                                    # asked one at a time, as the Images tab's rows do
        SV.theme_colour(p, 2, rel)
        SV.keeps_size(p, 2, rel)
    assert loads == []
    name = [r[len("images/"):] for r in rels]
    assert set(got) == set(name)
    assert got[name[0]] == {"path": mine, "keep": True, "colour": None, "skip": True}
    assert got[name[1]]["skip"] is False
    assert got[name[5]]["keep"] is False
    # the picture the theme only colors follows theme 1, one it picked does not
    assert SV.theme_falls_back(p, 2, rels[-1]) and not SV.theme_falls_back(p, 2, rels[0])


def test_a_themes_scenes_are_the_callers_own_copy(project):
    p = project[0]
    theme = scene_edit.theme_dir(p, 2)
    card = "/g/other/scene.radium"
    for read in (scene_edit.load, scene_edit.load_shown):
        read(theme)[card][0]["dx"] = 99
        assert read(theme)[card][0]["dx"] == 3


def test_one_click_reads_the_pictures_once(project, tmp_path, monkeypatch):
    from tests.test_gui_scene_editor import _open
    (tmp_path / "app").mkdir()
    with web_app(tmp_path / "app") as w:
        scenes = _open(w, project[0])
        w.run(scenes.set_preview_theme, 2)
        reads = _count(monkeypatch, scene_render, "_theme_pending")
        w.run(scenes._render_tree_preview, "/g/scene1")
        assert len(reads) == 1
        w.run(scenes._render_tree_preview, "/g/scene1")     # nothing is kept from one draw to the next
        assert len(reads) == 2


def test_a_held_file_is_read_once_and_the_threads_own_save_is_seen(project, monkeypatch):
    p, rels, _mine = project
    staged_changes.save(p, staged_changes.load(p))      # just saved: every look-up would read it again
    reads = _count(monkeypatch, staged_changes, "_fresh_entry")
    scene_render.pending_pictures(scene_edit.theme_dir(p, 2))
    assert len(reads) == 1
    with staged_changes.held():
        assert SV.set_names(p) == ["Standard", "70th"]
        SV.rename_set(p, 2, "Heisei")
        assert SV.set_names(p) == ["Standard", "Heisei"]
    SV.rename_set(p, 2, "Dark")
    assert SV.set_names(p) == ["Standard", "Dark"]


def test_a_change_made_in_a_held_draw_keeps_what_another_thread_saved(project):
    import threading
    p, _rels, _mine = project
    with staged_changes.held():
        SV.set_names(p)                                 # the draw has read the file
        t = threading.Thread(target=SV.rename_set, args=(p, 2, "Theirs"))
        t.start()
        t.join()
        side = staged_changes.load(p)                   # what a change starts from
        side["mine"] = 1
        staged_changes.save(p, side)
    assert SV.set_names(p) == ["Standard", "Theirs"]
    assert staged_changes.load(p)["mine"] == 1
