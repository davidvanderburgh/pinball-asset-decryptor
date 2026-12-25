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
               ": isTourney(u, scr) ?", 'if (n.kind === "pmode") return isBattle(n, scr)')      # (its panel in Not used)
    for ln in lines:
        assert any(a in ln for a in allowed), "a rule of the battle's own on the map: " + ln.strip()[:120]


def test_the_previews_action_button_plays_an_entry_as_the_machine_does():
    """Simon (2026-12-23: "ACTION is greyed out on the preview window"): it was, on every entry, though the machine's does
    something: it chooses the entry of a folder (2026-12-24), or starts it where the owner has it so."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    assert 'opts.action !== "start"' in js and "else if (actPlays) start();" in js
    assert "disabled=${!opens && !actPlays &&" in js and "Action opens folders only" not in js


# ---- Simon (2026-12-23: "Add a button on any folder (that can have the step function) to take the global switch for alt
# text ... by default step folders do NOT accept the alt text") -------------------------------------------------------

def test_a_folder_swaps_its_text_only_when_the_owner_switched_it_on(project):
    tree = PMn.load(project)
    assert not any(n.get("alt") for _p, n in PMn._walk(tree))
    assert not [ln for ln in _card(project) if ln.startswith("falt")]                       # off by default
    folder = next(n for n in tree if n["name"] == PMn.SPLIT_FOLDER)
    folder["items"].append({"name": "INNER", "kind": "folder", "style": "step", "alt": True,
                            "items": [_entry("X", "SOME MODE", alt=True)]})
    folder.update(alt=True, style="step")
    PMn.save(project, tree, unused=[], from_map=True)
    assert [ln for ln in _card(project) if ln.startswith("falt")] == ["falt SPLIT FLIPPER", "falt SPLIT FLIPPER/INNER"]
    tree = PMn.load(project)                                                                # a List has its own lines
    next(n for n in tree if n["name"] == PMn.SPLIT_FOLDER)["style"] = "list"
    PMn.save(project, tree, unused=[], from_map=True)
    assert [ln for ln in _card(project) if ln.startswith("falt")] == ["falt SPLIT FLIPPER/INNER"]
    assert next(n for n in PMn.load(project) if n["name"] == PMn.SPLIT_FOLDER)["alt"] is True   # kept for Step again


def test_the_machine_swaps_only_a_folder_the_card_names():
    src = _read(os.path.join(SDK, "pad_mode_runtime.c"))
    remind = src[src.index("static const char *frame_remind_now(void)\n{"):]
    assert "|| !falt_is(frame_path)" in remind[:remind.index("\n}")]      # Simon: the owner chooses, folder by folder
    closed = src[src.index("static const char *falt_open_now("):]
    closed = closed[:closed.index("\n}")]
    assert "if (!fremind || !falts_n || !name) return 0;" in closed and "if (!falt_is(path)) return 0;" in closed
    assert 'pw_word_at(PW_ALT_OPEN, "PRESS ACTION")' in closed and 'str_starts(p, "falt ")' in src
    keys = re.search(r"pw_keys\[PW_N\] = \{(.*?)\};", src, re.S).group(1)
    assert re.findall(r'"(\w+)"', keys)[10] == "alt_open" and dict((k, w) for k, w, _n in PMn.WORDS)["alt_open"] == "PRESS ACTION"


def test_the_map_offers_the_switch_on_every_folder_and_says_it_is_needed():
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    assert js.count("<${SwapChip} ") == 1 and "disabled=${list}" in js
    assert "Click ⇄ SWAP TEXT on a folder to show the player extra help. It is off by default." in js


def test_switching_it_on_shows_the_folder_closed_in_the_preview():
    """Simon (2026-12-23: "Doesn't seem to work here at least"): a folder's box opens it in the preview, and PRESS
    ACTION is the closed folder's line."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    assert "setSel(n), showClosed.current = true" in js and "const wasOpen = !closed && again" in js


# ---- Simon (2026-12-23: "All settings even when off must be available ... have a dock that is made of sub panels with the
# settings grouped inside them. A setting dragged back to anywhere on the dock automatically chooses the correct sub panel")

def test_a_folder_put_in_not_used_leaves_its_entries_listed_there(project):
    folder = {"name": "MINE", "kind": "folder", "items": [
        {"name": "DEEPER", "kind": "folder", "items": [{"name": "A", "kind": "hold"}]}, {"name": "B", "kind": "hold"}]}
    pads = {"name": "TEAM PLAY", "kind": "folder", "items": [{"name": "C", "kind": "hold"}]}
    off = [n for n in PMn._loose(PMn.clean([folder, pads]))]
    assert [n["name"] for n in off] == ["MINE", "DEEPER", "A", "B", "C"]      # PAD's own folder is the panel's title
    assert not any(n["items"] for n in off)
    assert PMn._loose(off) == off


def test_nothing_in_not_used_is_hidden_inside_a_folder(project):
    PMn.save(project, [], [{"name": "KEPT", "kind": "folder", "items": [{"name": "A", "kind": "hold"}]}])
    assert not any(n["items"] for n in PMn.load_unused(project))


def test_every_kind_of_entry_has_a_panel_and_the_whole_dock_takes_a_drop():
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    docks = js[js.index("const DOCKS = "):js.index("const dockOf = ")]
    for kind in ("mode", "time", "pmode", "hold", "folder"):
        assert '["%s", ' % kind in docks
    assert 'class="mm-side pm-dock" ...${target("unused")}' in js and "const off = loose([n]);" in js


# ---- Simon (2026-12-23: "START MENU USER HELP TEXT ... Add shortcuts to each one and when clicked do the red flashing
# thing on the preview window") -------------------------------------------------------------------------------------------

def test_every_line_that_helps_the_player_is_explained_and_can_be_shown():
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    rows = js[js.index("const HINT_ROWS = {"):js.index("const GO_BACK_WORDS")]
    got = re.findall(r'\["(\w+)", "([^"]+)", "([^"]+)"\]', rows)
    # every line the owner can write but a blank entry's (Simon, 2026-12-23: "I don't think we need this?")
    assert sorted(k for k, _when, _what in got) == sorted(set(PMn.FOLDER_WORD_KEYS) - {"hint_hold", "help_hold"})
    assert "Start menu user help text" in js and "Button hints" not in js
    assert "showOnPreview(k, when)" in js and "setTimeout(() => setDemo(null)" in js   # its own screen comes back


def test_an_example_on_the_preview_never_reaches_the_layout():
    """The example's folder and entries are made up: nothing on it may be clicked, dragged, typed in or picked."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    css = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "css", "tabs", "playopts.css"))
    assert "if (made) return;" in js and "if (!made && onShow" in js and "${demo ? null : moving ?" in js
    assert ".pm-demo .pm-screen, .pm-demo .pm-pad { pointer-events: none; }" in css


def test_the_preview_steps_through_what_is_switched_off_too():
    """Simon (2026-12-24, on SPLIT FLIPPER: "I should be able to press action and it offer the sub options in the
    preview. It doesn't ... the rule is the user can build everything it just won't work in game if it isn't enabled")."""
    js = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"))
    level = js[js.index("const levelOf = (folders) => {"):][:500]
    assert "filter(previewed)" in level and "listed(" not in level
    assert 'notOnTip(cur, m)' in js                     # ... and says the card leaves it out
