"""PAD-2256 (DoomWalrus666): "load scene assets into a specific theme ... without destroying the scene assets in
another theme".

Load from a file asks which theme the scenes go into. A file loaded into theme 2 becomes theme 2's own version of those
scenes, with their pictures and colors; theme 1, the other themes, the overlay and the Text tab stay as they are. The
editor then changes the theme's own version, and the strip's button gives a theme its own copy or takes it away.
"""
import copy
import json
import os

import pytest

from pinball_decryptor.core import colour_profile as cp
from pinball_decryptor.core import staged_changes, text_manifest
from pinball_decryptor.plugins.stern import scene_edit, scene_share, scene_variants as SV

PIL = pytest.importorskip("PIL.Image")

MINE = [{"op": "move", "node": 9, "dx": 1, "dy": 1}]
THEIRS = [{"op": "move", "node": 5, "dx": 3, "dy": 4}]
RED = cp._profile_dict(cp.Profile(name="Red", gain=(1.4, 0.6, 0.6)))


def _png(path, colour):
    PIL.new("RGB", (8, 8), colour).save(path)
    return str(path)


def _projects(tmp_path):
    """``(mine: Standard, DARK and LIGHT with theme 1's own edit, friend: another edit, a picture and a text edit)``."""
    from tests.test_gui_scene_editor import CARD, _seed
    mine, friend = tmp_path / "mine", tmp_path / "friend"
    man = _seed(mine)
    _seed(friend)
    rel = "images/" + next(o["image"] for o in man["objects"].values() if o.get("image"))
    scene_edit.save(str(friend), {CARD: THEIRS})
    side = staged_changes.load(str(friend))
    side["image"] = {rel: _png(tmp_path / "their.png", (0, 90, 0))}
    side[cp.IMAGE_SLOTS_KEY] = {rel: True}
    side[cp.FILE_PROFILES_KEY["images"]] = {rel: RED}
    staged_changes.save(str(friend), side)
    text_manifest.save(str(friend), [{"path": CARD, "original": "KAIJU", "replacement": "BEAST"}])
    scene_edit.save(str(mine), {CARD: MINE})
    p = str(mine)
    side = staged_changes.load(p)
    side["image"] = {rel: _png(tmp_path / "mine.png", (0, 0, 90))}
    staged_changes.save(p, side)
    SV.set_themes_on(p, True)
    assert SV.add_set(p, "DARK") == 2 and SV.add_set(p, "LIGHT") == 3
    SV.set_picture(p, 3, rel, _png(tmp_path / "light.png", (90, 90, 90)))
    return mine, friend, rel


def _others(project, but):
    """Everything of the project but theme *but*'s record: theme 1's edits file, picks and colors, the other themes."""
    side = copy.deepcopy(staged_changes.load(str(project)))
    sv = side.get("scene_variants") or {}
    for key, v in sv.items():
        if isinstance(v, dict):
            v.pop(str(but), None)
            for k in [k for k, w in v.items() if key == "scenes" and isinstance(w, dict)]:     # {scene: {theme: ..}}
                w = {n: x for n, x in v[k].items() if n != str(but)}
                v[k] = w
                if not w:
                    del v[k]
    sv = {k: v for k, v in sv.items() if v != {}}
    side["scene_variants"] = sv
    for key in (cp.IMAGE_SLOTS_KEY, cp.FILE_PROFILES_KEY["images"]):
        m = {r: v for r, v in (side.get(key) or {}).items() if not r.startswith("@%d:" % but)}
        side[key] = m
    for key in ("image_change_filter", "image_source_filter", "replacement_names"):    # the app's own housekeeping
        side.pop(key, None)
    with open(scene_edit.path_of(str(project)), encoding="utf-8") as f:
        return json.loads(f.read()), {k: v for k, v in side.items() if v not in ({}, [], None, "", False)}


def _saved(w, friend, path):
    from tests.test_gui_scene_editor import _open
    _open(w, friend)
    w.answers.append(path)
    assert w.call("text_scenes.edits_save", "all", True) == path


def test_a_file_loads_into_the_theme_picked_and_no_other(tmp_path):
    from tests.test_gui_scene_editor import CARD, _open
    from tests.webui_harness import web_app
    mine, friend, rel = _projects(tmp_path)
    path = str(tmp_path / "from sam.zip")
    with web_app(tmp_path, mfr="stern") as w:
        _saved(w, friend, path)
        _open(w, mine)
        before = _others(mine, 2)

        w.answers.extend([path, "cancel"])
        assert w.call("text_scenes.edits_load") is None
        spec = w.asked[-1]
        assert spec["kind"] == "pick" and [o["label"] for o in spec["options"]] == [
            "Theme 1: %s" % SV.set_names(str(mine))[0], "Theme 2: DARK", "Theme 3: LIGHT", "New theme..."]
        assert _others(mine, 2) == before and not SV.scene_edits(str(mine), 2)

        # nothing in DARK is the user's own yet, so nothing else is asked
        w.answers.extend([path, "2"])
        assert w.call("text_scenes.edits_load") == [CARD]
        assert w.asked[-1]["kind"] == "pick"
        assert _others(mine, 2) == before                     # theme 1 and LIGHT: byte for byte
        assert text_manifest.changed(str(mine)) == {}
        dark = scene_edit.theme_dir(str(mine), 2)
        assert scene_edit.ops_for(dark, CARD) == THEIRS and scene_edit.ops_for(str(mine), CARD) == MINE
        assert scene_edit.ops_for(scene_edit.theme_dir(str(mine), 3), CARD) == MINE     # LIGHT shows theme 1's
        own = SV.set_pictures(str(mine), 2)[rel]
        with open(own, "rb") as f, open(tmp_path / "their.png", "rb") as g:
            assert f.read() == g.read()
        side = staged_changes.load(str(mine))
        assert side[cp.IMAGE_SLOTS_KEY]["@2:" + rel] is True
        assert side[cp.FILE_PROFILES_KEY["images"]]["@2:" + rel]["name"] == "Red"
        s = w.state("text_scenes")
        assert "into theme 2 (DARK)" in s["caption_full"] and "Text tab edits" in s["caption_full"]
        assert s["preview_theme"] == 2 and s["tree_view"]["own_theme"] == 2 and s["tree_view"]["built"] == "theme"

        # a second file over DARK's own scene asks, and the backup and the reset are DARK's
        scene_edit.save(dark, {CARD: [{"op": "move", "node": 5, "dx": 9, "dy": 9}]})
        w.answers.extend([path, "2", {"choice": "reset", "backup": False}])
        assert w.call("text_scenes.edits_load") == [CARD]
        assert w.asked[-1]["kind"] == "conflicts" and "Drop this theme's scenes" in str(w.asked[-1]["buttons"])
        assert scene_edit.ops_for(dark, CARD) == THEIRS
        assert _others(mine, 2) == before


def test_the_editor_changes_the_theme_s_own_scene(tmp_path):
    from tests.test_gui_scene_editor import CARD, _open
    from tests.webui_harness import web_app
    mine, _friend, _rel = _projects(tmp_path)
    p = str(mine)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, mine)
        w.call("text_scenes.set_preview_theme", 2)
        tv = w.state("text_scenes")["tree_view"]
        assert tv["theme"] == 2 and tv["own_theme"] == 1 and tv["theme_scenes"] == 0
        # shared with theme 1 until the theme is given its own
        assert w.call("text_scenes.theme_scene", True) is True
        assert w.state("text_scenes")["tree_view"]["own_theme"] == 2
        dark = scene_edit.theme_dir(p, 2)
        assert scene_edit.ops_for(dark, CARD) == MINE
        svc = w.window.service("text").scenes
        w.run(svc._tree_batch, {CARD: MINE + THEIRS})
        assert scene_edit.ops_for(dark, CARD) == MINE + THEIRS and scene_edit.ops_for(p, CARD) == MINE
        assert w.call("text_scenes.tree_undo") is not False
        assert scene_edit.ops_for(dark, CARD) == MINE
        # As shipped: the theme's own scene with no edits, not theme 1's again
        w.answers.append("yes")
        assert w.call("text_scenes.tree_clear") is True
        assert scene_edit.ops_for(dark, CARD) == [] and scene_edit.has_own(dark, CARD)
        assert scene_edit.ops_for(p, CARD) == MINE
        w.answers.append("yes")
        assert w.call("text_scenes.theme_scene", False) is True
        assert not scene_edit.has_own(dark, CARD) and scene_edit.ops_for(dark, CARD) == MINE
        w.call("text_scenes.theme_scene", True)
        w.answers.append("yes")
        assert w.call("text_scenes.tree_clear_all") is True
        assert SV.scene_edits(p, 2) == {} and scene_edit.load(p) == {CARD: MINE}


def _no_themes(project):
    side = staged_changes.load(str(project))
    side.pop("scene_variants")
    staged_changes.save(str(project), side)


def test_a_project_without_themes_can_load_into_a_new_one(tmp_path):
    """Simon (2026-12-22): an old file "brought in as a THEME rather than a replacement scene for ... Theme 1"; a
    project with no themes yet took it into theme 1 without asking."""
    from tests.test_gui_scene_editor import CARD, _open
    from tests.webui_harness import web_app
    mine, friend, rel = _projects(tmp_path)
    _no_themes(mine)
    p, path, elsewhere = str(mine), str(tmp_path / "f.zip"), str(tmp_path / "elsewhere.zip")
    with web_app(tmp_path, mfr="stern") as w:
        _saved(w, friend, path)
        scene_edit.export_edits(str(friend), elsewhere)
        import zipfile
        with zipfile.ZipFile(elsewhere) as z:
            doc = json.loads(z.read(scene_edit.SHARE_MANIFEST))
        doc = {"format": doc["format"], "kind": doc["kind"],
               "scenes": {"/g/lcd/auto_loaded/%s/scene.radium" % ("f" * 40): THEIRS}}
        with zipfile.ZipFile(elsewhere, "w") as z:
            z.writestr(scene_edit.SHARE_MANIFEST, json.dumps(doc))
        _open(w, mine)
        before = staged_changes.load(p)

        # cancelled at the name, or nothing in the file is on this card: no theme is left behind
        w.answers.extend([path, "new", "cancel"])
        assert w.call("text_scenes.edits_load") is None
        assert [o["value"] for o in next(a for a in w.asked if a["kind"] == "pick")["options"]] == [1, "new"]
        assert SV.set_names(p) == ["Standard"] and not SV.themes_on(p)
        w.answers.extend([elsewhere, "new", "OLD ONE", "ok"])
        assert w.call("text_scenes.edits_load") is None
        assert SV.set_names(p) == ["Standard"] and not SV.themes_on(p)
        assert "scene_variants" not in staged_changes.load(p)

        # a name theme 1 has is asked for again
        w.answers.extend([path, "new", "Standard", "OLD ONE"])
        assert w.call("text_scenes.edits_load") == [CARD]
        assert "already a theme called Standard" in w.asked[-1]["message"]
        assert SV.set_names(p) == ["Standard", "OLD ONE"]
        assert scene_edit.ops_for(scene_edit.theme_dir(p, 2), CARD) == THEIRS
        assert scene_edit.ops_for(p, CARD) == MINE and staged_changes.load(p)["image"] == before["image"]
        assert "into theme 2 (OLD ONE)" in w.state("text_scenes")["caption_full"]
        assert w.state("text_scenes")["preview_theme"] == 2 and w.state("imgsets")["enabled"]

        # theme 1 is still a choice, and the one a project without themes starts on
        assert next(a for a in w.asked if a["kind"] == "pick")["value"] == 1
        w.answers.extend([path, "1", {"choice": "replace", "backup": False}])
        assert w.call("text_scenes.edits_load") == [CARD]
        assert scene_edit.ops_for(p, CARD) == THEIRS


def test_a_full_set_of_themes_offers_no_new_one(tmp_path):
    from tests.test_gui_scene_editor import _open
    from tests.webui_harness import web_app
    mine, friend, _rel = _projects(tmp_path)
    while len(SV.set_names(str(mine))) < SV.MAX_SETS:
        SV.add_set(str(mine))
    path = str(tmp_path / "f.zip")
    with web_app(tmp_path, mfr="stern") as w:
        _saved(w, friend, path)
        _open(w, mine)
        w.answers.extend([path, "cancel"])
        assert w.call("text_scenes.edits_load") is None
        spec = w.asked[-1]
        assert [o["value"] for o in spec["options"]] == list(range(1, SV.MAX_SETS + 1))
        assert "the most it can have" in spec["message"]


def test_a_theme_does_not_take_theme_1_s_size_mark_or_pictures(tmp_path):
    """Simon (2026-12-22): theme 1's picture placed pixel for pixel made the loaded theme's draw far too big, and a
    picture only theme 1 replaced showed in the file's scene."""
    from tests.test_gui_scene_editor import CARD, _open
    from tests.webui_harness import web_app
    mine, friend, rel = _projects(tmp_path)
    p, path, plain = str(mine), str(tmp_path / "f.zip"), str(tmp_path / "plain.zip")
    trees = json.loads((mine / "images" / "scene_textures" / "scene_tree.json").read_text(encoding="utf-8"))
    others = sorted("images/" + r for r in scene_share.manifest_drawers(trees[CARD]) if "images/" + r != rel)
    side = staged_changes.load(p)
    side[scene_edit.PLACE_KEY] = [rel]
    staged_changes.save(p, side)
    with web_app(tmp_path, mfr="stern") as w:
        _saved(w, friend, path)
        side = staged_changes.load(str(friend))
        side.pop("image")
        staged_changes.save(str(friend), side)
        _saved(w, friend, plain)
        _open(w, mine)
        w.answers.extend([path, "2"])
        assert w.call("text_scenes.edits_load") == [CARD]
        dark, light = scene_edit.theme_dir(p, 2), scene_edit.theme_dir(p, 3)
        assert scene_edit.placed_rels(p) == {rel} and scene_edit.placed_rels(dark) == frozenset()
        assert scene_edit.placed_rels(light) == {rel}         # picked on the Images tab: placed as theme 1's is

        # the file has no picture of its own there: the game's, in this theme only
        SV.set_picture(p, 2, rel, None)
        w.answers.extend([plain, "2"])
        assert w.call("text_scenes.edits_load") == [CARD]
        got = SV.set_pictures(p, 2)
        assert list(got) == [rel] and os.path.dirname(got[rel]) != os.path.dirname(os.path.join(p, rel))
        with PIL.open(got[rel]) as a, PIL.open(os.path.join(p, *rel.split("/"))) as b:
            assert a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()
        assert "1 picture theme 1 has replaced is the game's own here" in w.state("text_scenes")["caption_full"]
        assert os.path.basename(staged_changes.load(p)["image"][rel]) == "mine.png"
        assert not set(others) & set(got)

    # both survive a save of every scene, a theme file, and a theme removed before this one
    SV.set_picture(p, 2, rel, None)
    SV.load_pictures(p, 3, {rel: (SV.set_pictures(p, 3)[rel], False, False)})
    out = str(tmp_path / "all.zip")
    scene_share.export_all(p, out, None, trees)
    themes = scene_share.read_extras(out)["themes"]
    assert themes["pictures"][rel]["themes"]["3"]["place"] is False
    from pinball_decryptor.plugins.stern import theme_file as TF
    tf = str(tmp_path / "light.padtheme")
    TF.save(p, 3, tf)
    n = TF.load(p, tf)["n"]
    assert rel in SV.set_pictures(p, n) and rel not in scene_edit.placed_rels(scene_edit.theme_dir(p, n))
    SV.remove_set(p, 2)
    assert scene_edit.placed_rels(scene_edit.theme_dir(p, 2)) == frozenset()


def test_a_file_saved_without_pictures_leaves_theme_1_s(tmp_path):
    from tests.test_gui_scene_editor import CARD
    mine, friend, _rel = _projects(tmp_path)
    path = str(tmp_path / "edits.zip")
    scene_edit.export_edits(str(friend), path)
    trees = json.loads((mine / "images" / "scene_textures" / "scene_tree.json").read_text(encoding="utf-8"))
    dark = scene_edit.theme_dir(str(mine), 2)
    assert scene_share.game_pictures(dark, path, scene_share.read_extras(path), [CARD], trees) == ([], [])


def test_a_file_of_every_scene_carries_the_themes_scenes(tmp_path):
    from tests.test_gui_scene_editor import CARD
    mine, friend, _rel = _projects(tmp_path)
    p = str(mine)
    trees = scene_edit.trees(p) if hasattr(scene_edit, "trees") else json.load(
        open(os.path.join(p, "images", "scene_textures", "scene_tree.json"), encoding="utf-8"))
    dark = scene_edit.theme_dir(p, 2)
    scene_edit.own_copy(dark, CARD)
    scene_edit.save(dark, {CARD: THEIRS})
    out = str(tmp_path / "all.zip")
    counts = {}
    scene_share.export_all(p, out, None, trees, counts=counts)
    assert counts["theme_scenes"] == 1
    extras = scene_share.localise(str(friend), scene_share.read_extras(out), trees)
    report = {}
    scene_share.import_themes(str(friend), out, extras["themes"], report=report, trees=trees)
    assert report["scenes"] == 1
    assert scene_edit.ops_for(scene_edit.theme_dir(str(friend), 2), CARD) == THEIRS
    assert scene_edit.load(str(friend)) == {CARD: THEIRS}                      # (the friend's own, as it was)
    # removing a theme moves the later ones down with their scenes
    SV.remove_set(p, 3)
    assert scene_edit.ops_for(scene_edit.theme_dir(p, 2), CARD) == THEIRS


def test_the_colors_bar_keeps_a_theme_s_line_and_added_picture_with_the_theme(tmp_path):
    from tests.test_gui_scene_editor import CARD
    mine, _friend, _rel = _projects(tmp_path)
    p = str(mine)
    line, added = cp.text_rel(CARD, 9), "scene_textures/added/logo.png"
    sepia = cp.Profile(name="Sepia", saturation=0.3)
    first = copy.deepcopy(staged_changes.load(p))
    for kind, rel in (("text", line), ("images", added)):
        assert cp.own_profile(p, kind, "@2:" + rel) is None
        cp.store_own_profile(p, kind, "@2:" + rel, sepia)
        assert cp.own_profile(p, kind, "@2:" + rel).name == "Sepia"
        assert cp.own_profile(p, kind, rel) is None and cp.own_profile(p, kind, "@3:" + rel) is None
    assert set(SV.scene_looks(p, 2)) == {line, added}
    now = staged_changes.load(p)
    assert {k: v for k, v in now.items() if k != "scene_variants" and v} == {
        k: v for k, v in first.items() if k != "scene_variants" and v}
    # a game picture's theme key stays where it was kept
    assert cp.theme_look_key("@2:images/scene_textures/pic_1.png") is None and cp.theme_look_key(line) is None
    cp.store_own_profile(p, "images", "@2:" + added, None)
    assert added not in SV.scene_looks(p, 2)
