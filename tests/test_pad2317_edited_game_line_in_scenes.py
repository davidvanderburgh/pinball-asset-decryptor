"""PAD-2317 (DoomWalrus666): "the text of the Kaiju names are not reflecting the replacement text
from the text tab".  Godzilla's battle title cards hold TITANOSAURUS / EBIRAH in a box the game
fills; both the scene's row and the game program's were replaced on the Text tab, and the Scenes
preview still drew the game's original line there."""

import pytest

from pinball_decryptor.webui.game_filled import ranked_lines, sure_line

GAME = "/godzilla_pro/game"


def _row(original, replacement="", path=GAME):
    return {"path": path, "original": original, "replacement": replacement}


def test_a_line_carries_its_replacement():
    rows = [_row("TITANOSAURUS", "x", "/g/s/scene.radium"), _row("Titanosaurus", "Destroyah"),
            _row("TITANOSAURUS", "DESTROYAH"), _row("EBIRAH")]
    assert ranked_lines(rows, "TITANOSAURUS") == [("TITANOSAURUS", True, "DESTROYAH")]
    assert sure_line(rows, "TITANOSAURUS") == "TITANOSAURUS"         # matched by the original words
    # the scene's own row alone changes nothing the game writes
    assert ranked_lines([_row("EBIRAH", "BIOLLANTE", "/g/s/scene.radium"), _row("EBIRAH")], "EBIRAH") == [
        ("EBIRAH", True, "EBIRAH")]


def test_a_replacement_keeps_its_breaks_and_takes_the_same_sample():
    rows = [_row("GODZILLA\\nPOWERUP\\nLEVEL %d", "MOTHRA\\nBOOST %d")]
    assert ranked_lines(rows, "GODZILLA POWERUP LEVEL 3")[0][2] == "MOTHRA\\nBOOST 1"
    path = "P2_InActiveScore_Instance.InActivePlayer_Username_Instance"
    assert ranked_lines([_row("PLAYER %d", "PILOT %d")], "Inactive Player", path) == [("PLAYER 2", True, "PILOT 2")]
    assert ranked_lines([_row("EBIRAH", " ")], "EBIRAH") == [("EBIRAH", True, " ")]          # blanked


def test_scenes_draws_the_replacement_and_the_wipe_the_original(tmp_path):
    pytest.importorskip("PIL")
    from pinball_decryptor.core import text_manifest
    from tests.test_gui_scene_editor import _tv
    from tests.test_pad485_game_line_in_scenes import _project, _wait
    from tests.test_pad513_filled_boxes import _open, _paths
    from tests.webui_harness import web_app
    folder = _project(tmp_path, {"original": "KAIJU!", "replacement": "DESTROYAH!"}, two=True)
    rows = text_manifest.load(str(folder))
    rows.append({"path": GAME, "original": "KAIJU %d WINS", "replacement": "MONSTER %d WINS", "budget": 96})
    text_manifest.save(str(folder), rows)
    _paths(folder, ["Award_Textbox.Title"])

    def edit(original, new):
        rows = text_manifest.load(str(folder))
        next(r for r in rows if r["original"] == original)["replacement"] = new
        text_manifest.save(str(folder), rows)

    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        svc = w.window.service("text").scenes
        box = {x["name"] + str(x["depth"]): x["id"] for x in _tv(w)["layers"]}["Title1"]
        tries = lambda **k: w.run(lambda: svc._tree_tries(svc._tree_card()[0], svc._tman, **k)).get(box)  # noqa: E731
        w.call("text_scenes.tree_select", box)
        _wait(w, lambda: (_tv(w).get("props") or {}).get("id") == box)
        got = _tv(w)["props"]["try"]
        assert got["words"] == "DESTROYAH!" and got["options"] == ["DESTROYAH!", "MONSTER 1 WINS"]
        assert {d["node"]: d.get("shown") for d in w.run(lambda: svc._tdraws)
                if d["kind"] == "text"}[box] == "DESTROYAH!"
        assert tries(edited=False) == "KAIJU!"
        # a line picked in "Show it with" follows a later edit of it
        assert w.call("text_scenes.tree_try_words", box, "MONSTER 1 WINS") is True
        assert (tries(), tries(edited=False)) == ("MONSTER 1 WINS", "KAIJU 1 WINS")
        edit("KAIJU %d WINS", "TITAN NUMBER %d WINS")
        w.run(svc.text_edits_changed)
        _wait(w, lambda: ((_tv(w).get("props") or {}).get("try") or {}).get("words") == "TITAN NUMBER 1 WINS")
        # reverted: the game's own line again
        w.call("text_scenes.tree_try_words", box, None)
        edit("KAIJU!", "")
        w.run(svc.text_edits_changed)
        assert tries() == "KAIJU!"
        w.call("text_scenes.close")
