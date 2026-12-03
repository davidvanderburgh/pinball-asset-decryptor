"""Simon (2026-12-03): Nathan's first look at the Service menu tab was nearly empty, with no "automatic" button.

- Automatic layout is always there: the settings switched on, in PAD's folders.
- Example layout (Simon: "lets have another button - Example layout. Automatic works with what the person currently has
  turned on"): every setting in PAD's folders, nothing switched on or off ("Stand-ins only"): a setting on the map whose
  feature is off goes on the card as a stand-in row that does nothing.
- A fresh map says how to start."""
import inspect
import json
import os

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.webui.tabs import svcmenu

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _project(tmp_path, data):
    p = str(tmp_path)
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def test_a_placed_setting_with_its_feature_off_is_a_stand_in(tmp_path):
    p = _project(tmp_path, {})
    SM.save(p, dict(SM.load(p), pages=[{"name": "Players", "keys": ["handicap", "colour_blind"]}],
                    home=["music_mode"]))
    got = {j.KEY: j for j in SM.placeholder_jobs(p, set(), lambda *a, **k: None)}
    assert {"handicap", "colour_blind", "music_mode"} <= set(got)
    assert all(got[k].placeholder and got[k].wanted()[1] == 1 and got[k].wanted()[3]["help_text"] == SM.PLACEHOLDER_HELP
               for k in got)                            # Simon (2026-12-03): one value, 0, "Not set up yet"
    # with its feature on (a job of its own) it is no stand-in
    got = {j.KEY for j in SM.placeholder_jobs(p, {"handicap"}, lambda *a, **k: None)}
    assert "handicap" not in got
    # the picture settings, switched off for every card, are never one
    assert "brightness" not in SM.STANDIN_OK
    eng = inspect.getsource(E)
    assert "standin_menus.append(_ph)" in eng and "*standin_menus], log)" in eng


def test_example_layout_places_everything_and_switches_nothing(tmp_path):
    p = _project(tmp_path, {"handicap": {"on": False}})
    rows = [{"key": k, "on": k == "music_mode", "name": k} for k in ("music_mode", "edition", "handicap",
                                                                       "colour_blind", "boot_show", "game_history")]

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            pass

        def _project(self):
            return p

        def get(self, key, default=None):
            return {"settings": rows, "layout": {"rows_ed": 3, "rows_no_ed": 3}}.get(key, default)

        def _save(self, project, data, what):
            SM.save(project, data)
    before = SM.load(p)["on"]
    assert Tab().example_pages() is True
    got = SM.load(p)
    assert SM.placed_keys(got) == {r["key"] for r in rows}
    assert got["on"] == before                                  # nothing switched on or off


def test_the_map_has_both_buttons_and_a_start_hint():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    assert 'call("svcmenu.auto_pages")' in js and ">Automatic layout<" in js
    assert 'call("svcmenu.example_pages")' in js and ">Example layout<" in js
    assert "Back to automatic" not in js                       # always there now, not only once laid out
    assert "drag settings out of <b>Not used</b>" in js
    src = inspect.getsource(svcmenu.ServiceMenuTab._layout)
    assert 'not x["on"] and x["key"] not in placed' in src     # a stand-in is not one of Not used's


def test_folders_swap_and_followers_go_in_as_stand_ins():
    """Simon (2026-12-03): "if a user moves a folder in the same branch above another one they should swap places along
    with all and any child folders and settings", and "I cannot put saved progress and video modes into the plan? They
    just bounce back" - a setting that follows the project goes in as a stand-in, still switched off."""
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    assert 'if (sibling(to)) return "swap";' in js and "[ps[a], ps[b]] = [ps[b], ps[a]];" in js
    assert 'if (how === "swap") return "";' in js
    assert "if (!standIn && (info[key] || {}).can !== false) switchTo(key, to !== \"unused\");" in js
    assert "} else if (!wantOn && it.on === false) {" in js
