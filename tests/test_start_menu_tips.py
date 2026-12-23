"""Simon (2026-12-23): his layout as the example, and the Start menu tab's two welcome tips - "Add a check box for each to
never show this again but add the facility to turn it back on somewhere"."""

import os

import pytest

from pinball_decryptor.plugins.stern import practice_menu as PM

JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static", "js", "tabs")


def _js(name):
    with open(os.path.join(JS, name), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def game(monkeypatch):
    """A game with two modes, a battle and co-op, everything switched off."""
    entry = lambda name, g: {"name": name, "kind": "coop", "game": g, "coop_style": "normal", "items": []}   # noqa: E731
    monkeypatch.setattr(PM, "game_entries", lambda p, o=None: {"STANDARD": entry("STANDARD", "own"), "COMPETITION": entry("COMPETITION", "comp")})
    monkeypatch.setattr(PM, "game_modes", lambda p: ["BATTLE VS GIGAN", "TESLA STRIKE"])
    monkeypatch.setattr(PM, "battle_entry", lambda p: {"name": "SPLIT FLIPPER BATTLE", "on": False, "tournament": False,
                                                       "tourney": PM.BATTLE_TOURNEY})
    monkeypatch.setattr(PM, "coop_today", lambda p, o=None, every=False: [PM._coop_entry("CO-OP PLAY", "coop", "ask")] if every else [])


def test_the_example_is_simons_layout(tmp_path, game):
    project = str(tmp_path)
    PM.save_example(project)
    assert PM.has_layout(project)
    tree = PM.load(project)
    assert [n["name"] for n in tree] == ["STANDARD", "COMPETITION", PM.EXAMPLE_INVITE, "SPLIT FLIPPER", "GAME MODES",
                                         "FLIPPER TECHNIQUES", "CO-OP PLAY"]
    by = {n["name"]: n for n in tree}
    assert [n["name"] for n in by["SPLIT FLIPPER"]["items"]] == ["SPLIT FLIPPER NORMAL", "SPLIT FLIPPER TOURNAMENT"]
    assert [n["name"] for n in by["FLIPPER TECHNIQUES"]["items"]] == ["10 MINUTES", "5 MINUTES", "1 MINUTE"]
    assert {k for k, n in by.items() if n.get("alt")} == {"SPLIT FLIPPER", "GAME MODES"}
    assert PM.is_example(project, tree)


def test_the_example_leaves_nothing_twice(tmp_path, game):
    project = str(tmp_path)
    PM.save(project, [], [{"name": "TESLA STRIKE", "kind": "mode", "orig": "TESLA STRIKE", "items": []},
                          {"name": "MINE", "kind": "folder", "items": []}], from_map=True)
    PM.save_example(project)
    assert [n["name"] for n in PM.load_unused(project) if not n.get("auto")] == ["MINE"]


def test_a_new_card_shows_its_own_menu_and_not_the_example(tmp_path, game):
    project = str(tmp_path)
    tree = PM.load(project)
    assert not PM.has_layout(project)                                            # so the first tip opens by itself
    assert [n["name"] for n in tree] == ["STANDARD", "COMPETITION"] and not PM.is_example(project, tree)
    assert "TESLA STRIKE" in [n["name"] for n in PM.load_unused(project)]        # everything else is in Not used


def test_the_tips_are_switched_off_one_by_one_and_back_on_together():
    from pinball_decryptor.webui.tabs.attractmenu import AttractMenuTab

    class Tab(AttractMenuTab):
        app = None

        def __init__(self):
            self.state = {}

        def set(self, **kw):
            self.state.update(kw)
    t = Tab()
    t._show_tips()
    assert t.state["tips"] == {"map": True, "preview": True}
    t.set_tip("map", False)
    assert t.state["tips"] == {"map": False, "preview": True}
    t.set_tip(None, True)
    assert t.state["tips"] == {"map": True, "preview": True}


def test_both_tips_have_their_tick_and_the_tab_has_the_switch():
    tips = _js("startmenu_tips.js")
    assert "New to PAD?" in tips and "This is your preview" in tips and "Never show this again" in tips
    assert 'call("attractmenu.set_tip", "map", false)' in tips and 'call("attractmenu.set_tip", "preview", false)' in tips
    assert "pm-example-btn" in tips and "pm-example-btn" in _js("practice_map.js")          # what the arrow points at
    assert "Show the welcome tips" in _js("attractmenu.js") and "Show the welcome tips" in tips
