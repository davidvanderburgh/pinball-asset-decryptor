"""PAD-2701 (DoomWalrus666: his characters and abilities "should not be available as a standard for any author"): the
app ships no co-op characters and offers no ready-made abilities; a project made with them keeps them."""
import pathlib
import types

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.webui import help_content
from pinball_decryptor.webui.tabs import modes as M

ROOT = pathlib.Path(__file__).resolve().parents[1]
STERN = ROOT / "pinball_decryptor" / "plugins" / "stern"
JS = ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "modes_dialogs.js"


@pytest.fixture
def tab(tmp_path, monkeypatch):
    svc, state = M.ModesTab.__new__(M.ModesTab), {}
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "get", lambda k, d=None: state.get(k, d), raising=False)
    monkeypatch.setattr(svc, "project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(svc, "_say", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(svc, "_coop_preview", lambda project, chars: None, raising=False)
    monkeypatch.setattr(CP, "project_powers", lambda project: ("", []))
    monkeypatch.setattr(CP, "project_title", lambda project, probe=False: types.SimpleNamespace(
        label="Godzilla Premium/LE 1.16.0", key="godzilla_le-1.16"))
    return svc, state, str(tmp_path)


def test_no_characters_file_ships():
    assert not list(STERN.glob("coop_presets/*")) and not hasattr(M.ModesTab, "coop_chars_preset")


def test_the_dialog_offers_no_set_and_no_ready_made_ability(tab):
    svc, state, project = tab
    svc._publish_coop_chars(project)
    assert not {"preset", "abilities"} & set(state["coop_ch"]) and state["coop_ch"]["rows"] == []
    js = JS.read_text("utf-8")
    assert "Start from" not in js and "coop_chars_preset" not in js and "ch.preset" not in js
    text = pathlib.Path(help_content.__file__).read_text("utf-8")
    assert "Load Godzilla's set" not in text and "SHODAIGOJI" not in text and "Start from…" not in text


def test_a_project_with_the_old_set_keeps_its_characters_and_their_badges(tab):
    _svc, _state, project = tab
    CP.save_characters(project, {"pick": True, "theme": {"title": "CHOOSE YOUR GODZILLA"},
                                 "list": [{"name": "A", "ability": "tier2"},
                                          {"name": "B", "powers": CP.ABILITY_POWERS["powerups"]}]})
    got = CP.load_characters(project)
    assert [c["powers"] for c in got["list"]] == [["tier2"], CP.ABILITY_POWERS["powerups"]]
    assert CP.character_words(got["list"][1]) == "DOUBLE POWER-UPS, SAUCER, RAMPAGE, +1X JACKPOT"
    assert got["theme"]["title"] == "CHOOSE YOUR GODZILLA"


def test_no_powers_clears_a_character_and_a_rename_leaves_them(tab):
    svc, _state, project = tab
    CP.save_characters(project, {"pick": True, "list": [{"name": "A", "sub": "S", "powers": ["addball", "tier2"]}]})
    assert svc.coop_char_set(0, "B") and svc.coop_char_set(0, None, "T") and svc.coop_char_set(0, None, None, "H")
    assert svc.coop_char_set(0, None, None, None, "words")
    c = CP.load_characters(project)["list"][0]
    assert (c["name"], c["sub"], c["header"], c["text"], c["powers"]) == ("B", "T", "H", "words", ["addball", "tier2"])
    assert not svc.coop_char_set(0)
    assert svc.coop_char_no_powers(0) and CP.load_characters(project)["list"][0]["powers"] == []
    assert not svc.coop_char_no_powers(5)
