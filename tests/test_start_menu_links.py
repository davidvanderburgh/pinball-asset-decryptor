"""Simon (2026-12-16: "The new work we are doing should read from anything existing in the attract area"): the Start
menu tab reads what the Attract, Audio and Modes tabs set that touches the start menu."""
import os
import types

from pinball_decryptor.core import staged_changes
from pinball_decryptor.webui.tabs.attractmenu import AttractMenuTab

JS = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs", "attractmenu.js")


def _tab(services):
    t = AttractMenuTab.__new__(AttractMenuTab)
    t.window = types.SimpleNamespace(service=lambda ns: services.get(ns))
    return t


def test_the_flipper_code_hidden_screens_and_champions_are_read(tmp_path):
    p = str(tmp_path)
    staged_changes.save(p, {"attract_items": {"items": [], "champions": False, "hidden": [1, 2, 3],
                                              "code": {"keys": "LLRR", "items": [{"kind": "text", "text": "HI",
                                                                                  "seconds": 5}]}}})
    at = types.SimpleNamespace(get=lambda k: k == "replaced")
    l = _tab({"attract": at})._links(p)
    assert l["code"] == {"words": "left, left, right, right", "items": 1}
    assert l["hidden"] == 3 and l["replaced"] is True and l["champions"] is False


def test_nothing_set_reads_nothing(tmp_path):
    l = _tab({})._links(str(tmp_path))
    assert l["code"] is None and not l["hidden"] and not l["replaced"] and l["challenges"] == []


def test_the_card_says_each_one_and_sends_to_its_tab():
    js = open(JS, encoding="utf-8").read()
    assert "function Linked({ l })" in js and "<${Linked} l=${a.links || {}} />" in js
    assert "Presses on this menu never count towards the code." in js
    assert "They stay quiet while this menu is up." in js
    assert "They are not drawn on the map yet." in js
