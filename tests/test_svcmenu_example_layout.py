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
    assert 'if (at > 0.7) return "after";' in js and "[ps[a], ps[b]] = [ps[b], ps[a]];" in js
    assert 'if (how === "swap") return "";' in js
    assert "if (!standIn && (info[key] || {}).can !== false) switchTo(key, to !== \"unused\");" in js
    assert "} else if (!wantOn && it.on === false) {" in js


def test_example_is_simons_layout_and_clear_empties_the_menu():
    """Simon (2026-12-03): "this for the time being is the 'Example' setting" and "we had better have a 'Clear'
    button" - Example lays out his folders; Clear leaves nothing in the menu (not PAD's own grouping)."""
    every = [k for p in SM.EXAMPLE_LAYOUT["pages"] for k in p["keys"]] + SM.EXAMPLE_LAYOUT["machine"]
    ex = SM.example_layout(every, 3)
    by = {p["name"]: p for p in ex["pages"]}
    assert by["Custom Code"]["under"] == "machine" and by["Custom Code"]["keys"] == []
    # Simon (2026-12-05): his saved file's "silly places" - on Machine Settings itself, under Adjustments, an empty folder
    assert ex["machine"] == ["saved_progress", "edition"]
    assert by["Just a folder here"]["under"] == "adjust" and by["Just a folder here"]["keys"] == ["video_modes"]
    assert by["Another folder here"]["keys"] == [] and "in" not in by["Another folder here"]
    assert by["Alt. Mode Options"]["in"] == by["Alternative Modes"]["id"]
    assert by["Alternative Modes"]["in"] == by["Custom Code"]["id"]
    assert ex["names"]["alt_avail"] == "Alt. Modes Available"
    # a game with fewer settings and 2 a folder: the missing ones left out, the rest unplaced
    small = SM.example_layout(["boot_show", "boot_timer", "boot_flip"], 2)
    assert {p["name"]: p["keys"] for p in small["pages"]}["Boot Menu"] == ["boot_show", "boot_timer"]
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "svcmenu.js"), encoding="utf-8").read()
    assert 'call("svcmenu.clear_pages")' in js


def test_automatic_is_the_example_with_the_switched_on_settings():
    """Simon (2026-12-03): "build auto from this retaining all names as they stand"."""
    got = SM.auto_layout(["boot_show", "alt_avail", "coop_awards", "edition"], 3)
    by = {p["name"]: p for p in got["pages"]}
    assert set(by) == {"Custom Code", "Boot Menu", "Alternative Modes", "Alt. Mode Options", "Alt. Mode Extras"}
    assert by["Alt. Mode Options"]["keys"] == ["alt_avail"] and by["Alt. Mode Options"]["in"] == by["Alternative Modes"]["id"]
    assert by["Alternative Modes"]["keys"] == []           # kept: folders below it hold settings
    assert by["Custom Code"]["keys"] == [] and got["machine"] == ["edition"]   # Simon's file: on Machine Settings
    assert got["names"] == {"alt_avail": "Alt. Modes Available", "coop_awards": "CO-OP/Teams Awards"}
    # no room (2 a folder) or no place in the example: "Other Settings" inside the top folder
    more = SM.auto_layout(["boot_show", "boot_timer", "boot_flip", "new_thing"], 2)
    other = next(p for p in more["pages"] if p["name"] == SM.AUTO_SPILL)
    cc = next(p for p in more["pages"] if p["name"] == "Custom Code")
    assert other["keys"] == ["boot_flip", "new_thing"] and other["in"] == cc["id"]


def test_a_folder_let_go_on_empty_space_goes_beside_the_nearest_folder():
    """Simon (2026-12-04): "If I drag Alt. Mode Options ... It ends up attached to machine settings" - empty space no
    longer means "the parent at the top"; the folder goes above or below the nearest folder in the column under the
    pointer (its green line shows first), and a folder's own target does not let the map's drop take over."""
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    assert "const spaceAt = (x, y) =>" in js
    assert js.count("spaceAt((e.clientX - r.left) / fit, (e.clientY - r.top) / fit)") == 2   # dragover shows it, drop does it (the map's scale undone)
    assert '"before" : "after"' in js
    assert "e.preventDefault(); e.stopPropagation();       // the map's own empty-space drop" in js


def test_a_project_with_nothing_set_starts_on_the_example(tmp_path):
    """Simon (2026-12-05): what to show when nothing is set - "Answer is Example", and "Rows are fine"."""
    import json
    from pinball_decryptor.core import staged_changes

    def proj(name, data):
        p = tmp_path / name
        p.mkdir()
        if data is not None:
            (p / ".staged_changes.json").write_text(json.dumps(data), encoding="utf-8")
        return str(p)
    assert SM.untouched(proj("none", None))
    assert SM.untouched(proj("other", {"sound_modes": {}}))
    assert SM.untouched(proj("empty", {SM.STAGED_KEY: {"names": {"x": "y"}}}))
    assert not SM.untouched(proj("laid", {SM.STAGED_KEY: {"pages": []}}))
    assert not SM.untouched(proj("cleared", {SM.STAGED_KEY: {"cleared": True}}))
    assert not SM.untouched(proj("ticked", {SM.STAGED_KEY: {"on": ["boot_show"]}}))
    assert not SM.untouched("")
    # the tab lays it out once, after the menu is read, only with the map shown and nothing switched on
    from pinball_decryptor.webui.tabs import svcmenu
    import inspect
    src = inspect.getsource(svcmenu.ServiceMenuTab._done)
    assert "SM.untouched(project)" in src and 'not any(r.get("on")' in src and "self.example_pages()" in src
    assert staged_changes  # imported for the sidecar's name


def test_the_example_button_pulses_while_the_map_is_the_example():
    """Simon (2026-12-05): "When example layout is being displayed make the Example button pulse red border please.
    User needs to be aware it isnt really the best idea"."""
    from pinball_decryptor.webui.tabs import svcmenu
    rows = [{"key": k} for k in SM.STANDIN_OK]
    menu = {"rows_ed": 3, "rows_no_ed": 3}
    ex = SM.example_layout([r["key"] for r in rows], 3)
    mine = {"pages": [dict(p, id="other_" + p["id"], **({"in": "other_" + p["in"]} if p.get("in") else {}))
                      for p in ex["pages"]], "machine": ex["machine"], "home": []}
    assert svcmenu._is_example(mine, rows, menu)                 # ids differ: still the example
    moved = dict(mine, machine=list(reversed(mine["machine"])))
    assert not svcmenu._is_example(moved, rows, menu)            # a setting moved: not any more
    assert not svcmenu._is_example({"pages": [], "machine": [], "home": []}, rows, menu)
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "svcmenu.js"), encoding="utf-8").read()
    assert 'cls=${lay.example ? "sm-example-on" : ""}' in js
    css = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "css", "tabs",
                            "svcmenu.css"), encoding="utf-8").read()
    assert ".btn.sm-example-on" in css and "@keyframes sm-example-pulse" in css
