"""PR #63 review. Three folder levels must still undo a layout whose folders sit inside each other in a loop (a
hand-edited or damaged sidecar). The one-level rule before it broke such a loop; the depth count must too, or the
folders in the loop hang from no parent and their settings never reach the card."""
from pinball_decryptor.plugins.stern import service_menu as SM


def _chain_ends(pages):
    by = {p["id"]: p for p in pages}
    for p in pages:
        seen, at = set(), p
        while at.get("in"):
            assert at["id"] not in seen, "folder loop left in %r" % pages
            seen.add(at["id"])
            at = by[at["in"]]
        assert len(seen) < SM.FOLDER_DEPTH


def test_a_two_folder_loop_is_broken():
    got = SM._page_ids([{"id": "a", "name": "A", "keys": ["handicap"], "in": "b", "under": "machine"},
                        {"id": "b", "name": "B", "keys": ["image_set"], "in": "a", "under": "machine"}])
    _chain_ends(got)
    assert sum(1 for p in got if not p.get("in")) == 1


def test_a_three_folder_loop_is_broken():
    got = SM._page_ids([{"id": "a", "name": "A", "keys": [], "in": "c", "under": "machine"},
                        {"id": "b", "name": "B", "keys": [], "in": "a", "under": "machine"},
                        {"id": "c", "name": "C", "keys": [], "in": "b", "under": "machine"}])
    _chain_ends(got)


def test_three_levels_still_stand():
    got = SM._page_ids([{"id": "a", "name": "A", "keys": [], "under": "machine"},
                        {"id": "b", "name": "B", "keys": [], "in": "a", "under": "machine"},
                        {"id": "c", "name": "C", "keys": [], "in": "b", "under": "machine"},
                        {"id": "d", "name": "D", "keys": [], "in": "c", "under": "machine"}])
    ins = {p["id"]: p.get("in") for p in got}
    assert ins["b"] == "a" and ins["c"] == "b" and not ins["d"]


def test_the_start_hint_keeps_its_space():
    """htm drops whitespace that holds a line break at the edge of a text, so "press" then a new line then <b> read
    "pressExample layout" on the map."""
    import os
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui",
                           "static", "js", "tabs", "svcmenu.js"), encoding="utf-8").read()
    assert "or press <b>Example layout</b>" in js
