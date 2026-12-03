"""Simon (2026-12-03): "We need an undo feature (and redo) we also need a save and load please."

The map remembers itself before every change (svcmenu.js snap/remember) and Undo / Redo hand the remembered map to
svcmenu.apply_layout; Save layout... writes the menu to a file and Load layout... puts it onto a project, skipping
settings that project does not have."""
import json
import os

from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.webui.tabs import svcmenu

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _project(tmp_path, data):
    p = str(tmp_path / "proj")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def _tab(p, files, switched):
    rows = [{"key": "handicap", "on": True, "value": 1}, {"key": "image_set", "on": True, "value": 1},
            {"key": "music_mode", "on": False, "value": 1}, {"key": "saved_progress", "on": False, "can": False}]

    class Window:
        def ask_save(self, *a, **k):
            return files["save"]

        def ask_open(self, *a, **k):
            return files["open"]

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.window = Window()
            self.said = []

        def _project(self):
            return p

        def get(self, key, default=None):
            return {"settings": rows, "layout": {"rows_no_ed": 3}}.get(key, default)

        def _save(self, project, data, what):
            SM.save(project, data)

        def set_row(self, key, on):
            switched.append((key, on))
            return True

        def toast(self, text, level="info"):
            self.said.append((level, text))
    return Tab()


def test_undo_puts_the_map_back(tmp_path):
    p = _project(tmp_path, {})
    switched = []
    tab = _tab(p, {}, switched)
    st = {"home": ["handicap"], "machine": [], "names": {"handicap": "Odds"}, "values": {"image_set": 2},
          "pages": [{"id": "a", "name": "Look", "keys": ["image_set", "nonsense"]}], "off": ["image_set", "music_mode"]}
    assert tab.apply_layout(st) is True
    got = SM.load(p)
    # Simon (2026-12-03): Special Settings is a folder - "home" is read as that folder's settings
    assert got["home"] == [] and got["pages"][0]["keys"] == ["handicap"]
    assert got["pages"][1]["keys"] == ["image_set"]                                     # an unknown key dropped
    assert got["names"] == {"handicap": "Odds"} and got["values"]["image_set"] == 2
    assert switched == [("image_set", False)]           # music_mode already off; saved_progress cannot be switched
    # a folder over the rows is refused, as a drag would be
    assert tab.apply_layout({"pages": [{"name": "X", "keys": ["handicap", "image_set", "music_mode", "edition"]}],
                             "home": ["handicap", "image_set", "music_mode", "saved_progress"]}) is False


def test_a_layout_saves_and_loads(tmp_path):
    p = _project(tmp_path, {"service_menu": {"home": ["handicap"], "names": {"handicap": "Odds"},
                                             "pages": [{"id": "a", "name": "Look", "keys": ["image_set"]}]}})
    out = str(tmp_path / "menu.json")
    switched = []
    tab = _tab(p, {"save": out, "open": out}, switched)
    assert tab.save_layout() is True
    saved = json.load(open(out, encoding="utf-8"))
    assert saved["kind"] == "pad-service-menu-layout" and saved["home"] == [] and saved["pages"][0]["keys"] == ["handicap"]
    assert saved["on"] == ["handicap", "image_set"] and "music_mode" in saved["off"]
    # onto another project, with a setting it does not have
    saved["pages"][1]["keys"].append("not_here")
    saved["off"] = ["image_set"]
    saved["on"] = ["handicap", "music_mode"]
    json.dump(saved, open(out, "w", encoding="utf-8"))
    q = _project(tmp_path / "other", {})
    tab2 = _tab(q, {"open": out}, switched)
    assert tab2.load_layout() is True
    got = SM.load(q)
    assert got["home"] == [] and got["pages"][0]["keys"] == ["handicap"] and got["pages"][1]["name"] == "Look"
    assert got["names"] == {"handicap": "Odds"}
    assert ("image_set", False) in switched and ("music_mode", True) in switched
    assert "1 setting(s) this project does not have were skipped" in tab2.said[-1][1]
    # not a layout
    json.dump({"kind": "something else"}, open(out, "w", encoding="utf-8"))
    assert tab2.load_layout() is False and tab2.said[-1][0] == "error"


def test_the_map_has_the_buttons_and_keys():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    for bit in ("↶ Undo", "↷ Redo", "Save layout…", "Load layout…", 'call("svcmenu.apply_layout", st)',
                'k === "z" && !e.shiftKey', "remember();"):
        assert bit in js


def test_a_damaged_or_too_deep_layout_is_refused_with_a_message(tmp_path):
    """PR #62 review: a hand-edited file's odd values are skipped, never a crash; a folder in a folder in a folder is
    refused as the map refuses it; a name gets the game's room (16 here), not 40."""
    out = str(tmp_path / "menu.json")
    p = _project(tmp_path, {})
    switched = []
    tab = _tab(p, {"open": out}, switched)
    json.dump({"kind": "pad-service-menu-layout", "home": "handicap", "machine": 5,
               "pages": [{"id": "a", "name": 7, "keys": 3}, "x"], "off": 9, "values": {"handicap": True},
               "names": {"handicap": "A very long name for handicap"}}, open(out, "w", encoding="utf-8"))
    assert tab.load_layout() is True and tab.said[-1][0] == "success"
    got = SM.load(p)
    assert got["home"] == [] and got["pages"][0]["keys"] == [] and got["values"] == {}
    assert got["names"] == {"handicap": "A very long name"}
    json.dump({"kind": "pad-service-menu-layout",
               "pages": [{"id": "a", "name": "A", "keys": []}, {"id": "b", "name": "B", "keys": [], "in": "a"},
                         {"id": "c", "name": "C", "keys": [], "in": "b"}, {"id": "d", "name": "D", "keys": [], "in": "c"}]},
              open(out, "w", encoding="utf-8"))
    assert tab.load_layout() is False and tab.said[-1][0] == "error"                 # four deep (three at most)
    assert [x["id"] for x in SM.load(p)["pages"]] == [SM.SPECIAL_ID, "a"]          # left as it was


def test_load_layout_waits_for_the_file_before_its_undo_step():
    """PR #62 review: Load layout's Undo step is kept only when a layout was loaded (not on Cancel)."""
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
               encoding="utf-8").read()
    assert 'call("svcmenu.load_layout").then((ok) => ok &&' in src
    assert 'remember(); call("svcmenu.load_layout")' not in src
