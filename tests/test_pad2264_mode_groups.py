"""PAD-2264: folders in the Modes list, for a person with many modes to keep in order.

They only sort the app's list: kept in ``groups.json`` beside the modes, for every maker, they follow a
mode through duplicate, copy, a file of modes and delete, and they never change a mode's place on the
card, reach a build or make one run again."""
import importlib
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from pinball_decryptor.core import mode_groups as MG
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW
from tests.webui_harness import web_app

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / "pinball_decryptor" / "webui" / "static" / "js"
CARD = "godzilla_pro-1_15_0_spike2.Release.8G.sdcard.raw"


def _card_project(path):
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(path, CARD), "input_name": CARD}, f)
    return str(path)


def _kept(folder):
    return [(g["name"], g["modes"]) for g in MG.load(str(folder))]


def _order(project):
    return [slug for slug, _spec in MP.list_modes(project)[0]]


def _set(folder, name, modes, old=""):
    res = MG.act(str(folder), "set", {"old": old, "name": name, "modes": modes})
    assert res["ok"], res
    return res


# ---------------------------------------------------------------- the shared layer
def test_a_folder_is_made_edited_and_removed(tmp_path):
    d = str(tmp_path)
    _set(d, "  Drop   targets ", ["a", "b"])
    _set(d, "Ramps", ["c"])
    assert _kept(d) == [("Drop targets", ["a", "b"]), ("Ramps", ["c"])]
    MG.act(d, "move", {"modes": ["b"], "to": "ramps"})              # one folder at a time, any capitals
    assert _kept(d) == [("Drop targets", ["a"]), ("Ramps", ["c", "b"])]
    MG.act(d, "move", {"modes": ["c"], "to": ""})
    assert _kept(d) == [("Drop targets", ["a"]), ("Ramps", ["b"])]
    _set(d, "DROP TARGETS", ["a", "b"], old="Drop targets")         # a new spelling of its own name
    assert _kept(d) == [("DROP TARGETS", ["a", "b"]), ("Ramps", [])]
    MG.act(d, "remove", {"name": "Ramps"})
    MG.act(d, "remove", {"name": "DROP TARGETS"})
    assert os.listdir(d) == []                                      # no folders: no file left behind


def test_a_refusal_says_why_and_changes_nothing(tmp_path):
    d = str(tmp_path)
    _set(d, "Ramps", ["a"])
    _set(d, "Loops", ["b"])
    for op, args, words in [
            ("set", {"name": "  "}, "Give the folder a name."),
            ("set", {"name": "RAMPS", "modes": ["b"]}, "There is already a folder called Ramps."),
            ("set", {"old": "Loops", "name": "ramps"}, "There is already a folder called Ramps."),
            ("set", {"old": "Gone", "name": "New"}, "There is no folder called Gone any more."),
            ("move", {"modes": ["a"], "to": "Gone"}, "There is no folder called Gone any more."),
            ("nonsense", None, "There are no modes to put in a folder yet.")]:
        res = MG.act(d, op, args)
        assert (res["ok"], res["error"]) == (False, words)
        assert _kept(d) == [("Ramps", ["a"]), ("Loops", ["b"])]
    assert MG.act("", "set", {"name": "x"})["ok"] is False
    assert MG.act(str(tmp_path / "none"), "set", {"name": "x"})["ok"] is False


@pytest.mark.parametrize("text", ["", "{", "[]", "7", "null", '{"groups": 3}', '{"groups": [1, {"name": 2}, {"name": ""}]}'])
def test_a_file_that_does_not_read_is_no_folders(tmp_path, text):
    (tmp_path / "groups.json").write_text(text, encoding="utf-8")
    assert MG.load(str(tmp_path)) == []


def test_a_hand_edited_file_is_put_right(tmp_path):
    (tmp_path / "groups.json").write_text(json.dumps({"groups": [
        {"name": "A", "modes": ["x", "x", 5, "y"]}, {"name": "a", "modes": ["z"]}, {"name": "B", "modes": ["x"]},
        {"name": "C"}]}), encoding="utf-8")
    assert _kept(tmp_path) == [("A", ["x", "y"]), ("B", []), ("C", [])]


# ---------------------------------------------------------------- Stern: never on the card
def test_folders_change_no_order_and_no_build_fingerprint(tmp_path):
    from pinball_decryptor.core import team_sync
    from pinball_decryptor.webui import write_scan
    project = _card_project(tmp_path / "p")
    slugs = [MP.new_mode(project, n)[0] for n in ("Rush", "Blitz", "Storm")]
    look = lambda: (MW.modes_fingerprint(project), MW._assets_fingerprints(project),      # noqa: E731
                    write_scan._modes_fingerprint(project), team_sync._mode_files(project),
                    _order(project))
    before = look()
    assert sorted(before[-1]) == sorted(slugs)
    assert before[2] is not None
    _set(MP.modes_dir(project), "Last first", [slugs[2], slugs[0]])
    assert os.path.isfile(os.path.join(MP.modes_dir(project), "groups.json"))
    assert look() == before


def test_a_jjp_build_leaves_the_file_out(tmp_path):
    spec = importlib.util.spec_from_file_location("mkjjpmodes_2264", ROOT / "tools" / "jjp_emu" / "mkjjpmodes.py")
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    (tmp_path / "1_rush.mode").write_text("name = Rush\n", encoding="utf-8")
    _set(tmp_path, "A", ["1_rush.mode"])
    names = [os.path.basename(p if isinstance(p, str) else p[0]) for p in mk.folder_files(str(tmp_path))]
    assert "1_rush.mode" in names and "groups.json" not in names


# ---------------------------------------------------------------- Stern: the folder follows the mode
def test_stern_duplicate_and_delete(tmp_path):
    project = str(tmp_path)
    slug, _ = MP.new_mode(project, "Rush")
    _set(MP.modes_dir(project), "Fast", [slug])
    copy, _ = MP.duplicate_mode(project, slug)
    assert _kept(MP.modes_dir(project)) == [("Fast", [slug, copy])]
    MP.delete_mode(project, slug)
    assert _kept(MP.modes_dir(project)) == [("Fast", [copy])]
    MP.delete_mode(project, copy)
    assert _kept(MP.modes_dir(project)) == [("Fast", [])]            # an emptied folder stays


def test_stern_code_mode_duplicate_and_delete(tmp_path):
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    project = str(tmp_path)
    MT.new_code_mode(project, "Blitz")
    _set(MP.modes_dir(project), "C", ["blitz"])
    copy, _ = MT.duplicate_code_mode(project, "blitz")
    assert _kept(MP.modes_dir(project)) == [("C", ["blitz", copy])]


def test_copy_to_another_card_takes_the_folders_and_the_new_names(tmp_path):
    a, b = _card_project(tmp_path / "a"), _card_project(tmp_path / "b")
    rush, blitz = MP.new_mode(a, "Rush")[0], MP.new_mode(a, "Blitz")[0]
    _set(MP.modes_dir(a), "Fast", [rush])
    _set(MP.modes_dir(a), "Other", [blitz])
    there = MP.new_mode(b, "Rush")[0]                                # the same folder name is taken over there
    _set(MP.modes_dir(b), "Mine", [there])
    MP.copy_modes(a, b, slugs=[rush])
    new = [s for s in _order(b) if s != there]
    assert len(new) == 1
    assert _kept(MP.modes_dir(b)) == [("Mine", [there]), ("Fast", new)]     # and not the folder of a mode left behind


def test_a_file_of_modes_carries_their_folders(tmp_path):
    a, b = _card_project(tmp_path / "a"), _card_project(tmp_path / "b")
    rush, blitz = MP.new_mode(a, "Rush")[0], MP.new_mode(a, "Blitz")[0]
    _set(MP.modes_dir(a), "Fast", [rush])
    _set(MP.modes_dir(a), "Other", [blitz])
    z = str(tmp_path / "modes.zip")
    MP.export_modes(a, z, slugs=[rush])
    MP.import_modes(z, b)
    assert _kept(MP.modes_dir(b)) == [("Fast", [rush])]


def test_a_shared_game_carries_the_folders_and_keeps_the_owners_own(tmp_path):
    from pinball_decryptor.core import game_file
    from tests.test_pad1408_shared_game import _card_project as stocked
    a, b = stocked(tmp_path, "a"), stocked(tmp_path, "b")
    rush = MP.new_mode(a, "Rush")[0]
    _set(MP.modes_dir(a), "Fast", [rush])
    own = MP.new_mode(b, "Own")[0]
    _set(MP.modes_dir(b), "Mine", [own])
    z = str(tmp_path / "game.zip")
    game_file.export_game(a, z, name="G")
    game_file.import_game(z, b)
    assert _kept(MP.modes_dir(b)) == [("Mine", [own]), ("Fast", [rush])]


def test_reset_modes_takes_the_folders_too(tmp_path):
    from pinball_decryptor.core import project_reset as PR
    project = _card_project(tmp_path / "p")
    slug = MP.new_mode(project, "Rush")[0]
    _set(MP.modes_dir(project), "Fast", [slug])
    PR.drop_records(project, ["modes"])
    PR.restore_snapshots(project, ["modes"])
    assert not os.path.exists(os.path.join(MP.modes_dir(project), "groups.json"))


# ---------------------------------------------------------------- the other makers
def _maker(name):
    if name in ("s1m", "cgm", "pgm"):               # PAD-2162: Spike 1 and Chicago Gaming copy Spooky's module
        from pinball_decryptor.plugins import padrules_modes
        return padrules_modes.maker(name)
    return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % name)


@pytest.mark.parametrize("maker", ["jjp", "spooky", "pb", "bof", "s1m", "cgm", "pgm"])
def test_other_makers_duplicate_and_delete(tmp_path, monkeypatch, maker):
    M = _maker(maker)
    folder = tmp_path / "title"
    folder.mkdir()
    monkeypatch.setattr(M, "title_dir", lambda label, seed=True: str(folder))
    (folder / "1_rush.mode").write_text("name = Rush\n", encoding="utf-8")
    _set(folder, "Fast", ["1_rush.mode"])
    new = M.duplicate_mode("Title", "1_rush.mode")
    new = os.path.basename(new if isinstance(new, str) else new[0])
    assert _kept(folder) == [("Fast", ["1_rush.mode", new])]
    M.delete_mode("Title", "1_rush.mode")
    assert _kept(folder) == [("Fast", [new])]


def test_every_modes_tab_has_the_folder_rpc():
    from pinball_decryptor.webui.tabs.modes import ModesTab
    for name in ["list_group"] + [ns + "_group" for ns in ("jjp", "spk", "pb", "bof", "apm", "dpm", "s1m", "cgm", "pgm")]:
        assert getattr(getattr(ModesTab, name), "__pad_rpc__", False), name


# ---------------------------------------------------------------- the tabs
@pytest.fixture
def preview_on(monkeypatch):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")


def test_the_stern_tab_publishes_and_changes_the_folders(tmp_path, preview_on):
    from tests.test_app_run_logic_modes import _project
    project = tmp_path / "proj"
    project.mkdir()
    slug, _ = MP.new_mode(str(project), "Rush")
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, project)
        w.drain()
        assert w.state("modes")["mode_groups"] == []
        res = w.call("modes.list_group", "set", {"name": "Fast", "modes": [slug]})
        assert res["ok"]
        assert w.state("modes")["mode_groups"] == [{"name": "Fast", "modes": [slug]}]
        assert w.call("modes.list_group", "set", {"name": "fast"})["error"] == "There is already a folder called Fast."
        assert w.state("modes")["mode_groups"] == [{"name": "Fast", "modes": [slug]}]


def test_the_jjp_tab_publishes_the_folders_and_still_seeds_a_new_title(tmp_path, preview_on, monkeypatch):
    from tests.test_pad1384_jjp_code_modes import _fake_code
    from tests.test_webui_modes_jjp import select_card
    _fake_code(tmp_path, monkeypatch)
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("ui.select_tab", "modes")
        select_card(w, "Wonka-v03.03")
        fn = w.call("modes.jjp_new", "Rush", "form")
        assert w.call("modes.jjp_group", "set", {"name": "Fast", "modes": [fn]})["ok"]
        st = w.state("modes")["jjp"]
        assert st["mode_groups"] == [{"name": "Fast", "modes": [fn]}]
        assert fn in json.dumps(st)


# ---------------------------------------------------------------- the page
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_list_puts_folders_first_and_keeps_the_rows_order_inside():
    src = (JS / "tabs" / "modes_groups.js").read_text(encoding="utf-8")
    start = src.index("export function arrange(")
    fn = src[start:src.index("\n}\n", start) + 3]
    js = fn + """
      const r = arrange(["a","b","c","d"].map((k) => ({k})), [{name:"Z",modes:["d","b","gone"]},{name:"E",modes:["b"]}], (x) => x.k);
      console.log(JSON.stringify([r.folders.map((f) => [f.name, f.rows.map((x) => x.k)]), r.loose.map((x) => x.k)]));"""
    got = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert json.loads(got.stdout) == [[["Z", ["b", "d"]], ["E", []]], ["a", "c"]], got.stderr


def test_both_mode_lists_use_the_one_folder_module():
    for name in ("modes.js", "modes_jjp.js"):
        src = (JS / "tabs" / name).read_text(encoding="utf-8")
        assert "useFolders(" in src and "NewFolderButton" in src, name
