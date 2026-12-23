"""David and Simon (2026-12-23): the start menu is one system. A mode adds ordinary entries, in ordinary folders, and the
owner lays them out on the Start menu tab: moved, renamed, timed, given help text, left off, their folder a Step screen or
a List. The Split Flipper Battle's tournament once got a step of its own behind Action on the battle's entry, which took
all of that away. These fail when a mode gets such a step again. If one is really wanted, ask David Vanderburgh
(davidvanderburgh) or Simon (simonpaterson-oss) before changing them."""
import glob
import os
import re
import types

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as PMn

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
#: the runtime's own files: they define the step's call, and no mode uses it
RUNTIME = ("pad_mode_runtime.c", "pad_mode.h")
WHY = "%s puts a start menu entry behind a step of its own: add it with pm_challenge_add and pm_challenge_folder instead"


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def test_no_mode_puts_an_entry_behind_a_step_of_its_own():
    files = glob.glob(os.path.join(SDK, "**", "*.c"), recursive=True) + glob.glob(os.path.join(SDK, "**", "*.h"), recursive=True)
    files += glob.glob(os.path.join(ROOT, "pinball_decryptor", "**", "*.py"), recursive=True)      # (block modes write C)
    files = [p for p in files if os.path.basename(p) not in RUNTIME]
    assert any(p.endswith("battle_mode.c") for p in files) and any(p.endswith("block_modes.py") for p in files)
    for p in files:
        assert not re.search(r"\bpm_challenge_version\b", _read(p)), WHY % os.path.relpath(p, ROOT)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(CP, "project_title", lambda _p: types.SimpleNamespace(game_dir="godzilla_le"))
    data = staged_changes.load(str(tmp_path))
    data["battle"] = {"on": True, "tournament": True}
    staged_changes.save(str(tmp_path), data)
    return str(tmp_path)


def _card(project):
    return PMn.arrange("", PMn.load(project), unused=PMn.load_unused(project), keys=PMn.card_keys(project)).splitlines()


def _entry(name, orig, **more):
    return dict({"name": name, "kind": "pmode", "orig": orig, "items": []}, **more)


BATTLE, TOUR = "SPLIT FLIPPER KAIJU BATTLE", "BATTLE TOURNAMENT"


@pytest.mark.parametrize("orig,key", [(BATTLE, "SPLIT FLIPPER NORMAL"), (TOUR, "SPLIT FLIPPER TOURNAMENT")])
def test_the_battles_entries_take_all_an_entry_can_have(project, orig, key):
    """Each of the two alike: its place, name, help text and timer reach the card, and it can be left off."""
    other = _entry("OTHER", TOUR if orig == BATTLE else BATTLE)
    mine = _entry("MY FIGHT", orig, help="THREE FIGHTERS EACH", times=[10, 5])
    PMn.save(project, [{"name": "FIGHTS", "kind": "folder", "items": [mine]}, other], unused=[], from_map=True)
    got = _card(project)
    assert "place FIGHTS|%s|MY FIGHT" % key in got
    assert "phrase FIGHTS/MY FIGHT|2000|THREE FIGHTERS EACH|2000" in got       # (a Step screen's help line)
    assert "etime FIGHTS|MY FIGHT|10,5" in got
    PMn.save(project, [_entry("MY FIGHT", orig), other], unused=[], from_map=True)          # on the start menu itself
    assert "place |%s|MY FIGHT" % key in _card(project)
    PMn.save(project, [other], unused=[_entry("MY FIGHT", orig)], from_map=True)
    got = _card(project)
    assert "unplace %s" % key in got and not [ln for ln in got if ln.startswith("place ") and key in ln]


@pytest.mark.parametrize("style", ["step", "list"])
def test_their_folder_is_the_owners_to_change(project, style):
    tree = PMn.load(project)
    folder = next(n for n in tree if n["name"] == PMn.SPLIT_FOLDER)
    folder.update(name="BIG FIGHTS", style=style)
    PMn.save(project, tree, unused=[], from_map=True)
    got = _card(project)
    assert "fstyle BIG FIGHTS|%s" % style in got
    assert [ln for ln in got if ln.startswith("place ")] == [
        "place BIG FIGHTS|SPLIT FLIPPER NORMAL", "place BIG FIGHTS|SPLIT FLIPPER TOURNAMENT"]
    names = [n["name"] for _p, n in PMn._walk(PMn.shown_tree(project))]
    assert PMn.SPLIT_FOLDER not in names                                                    # PAD does not make it again


def test_the_map_refuses_the_battle_nothing():
    """practice_map.js names the battle's boxes only to say what they are and what switches them on: never in what may
    be dropped where (whyNot) or in a drop itself."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    lines = [ln for ln in js.splitlines() if re.search(r"\bis(Battle|Tourney)\(", ln)]
    allowed = ("const placeOf", "needsIn(n, m) ===", "const boxTip", ": isBattle(n, scr) ?", "if (isBattle(node, scr)",
               ": isTourney(u, scr) ?")
    for ln in lines:
        assert any(a in ln for a in allowed), "a rule of the battle's own on the map: " + ln.strip()[:120]


def test_the_previews_action_button_plays_an_entry_as_the_machine_does():
    """Simon (2026-12-23: "ACTION is greyed out on the preview window"): it was, on every entry, though Action plays one
    on the machine unless the owner turned that off."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    assert 'opts.action !== "none"' in js and "else if (actPlays) start();" in js
    assert "disabled=${!opens && !actPlays &&" in js and "Action opens folders only" not in js
