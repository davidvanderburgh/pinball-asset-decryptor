"""PAD-2508: the official-card table knows Spike 3 releases, beside the Spike 2 ones.

Star Wars ELG 1.10 came out on both boards under one ``.sidx`` name, so a Spike 3 release has a key of its own.
"""
import copy

import pytest

from pinball_decryptor.plugins.stern import stock_prints as sp
from scripts import make_stock_prints as maker
from tests.test_stern_stock_prints import (FOLDER, PIC_A, PIC_B, PIC_NEW, SIDX, _cards, _digest, _official_files,
                                           _project)

KEY3 = "turtles_pro-1_59_0_spike3.sidx"
CARD3 = "turtles_pro-1_59_0_spike3.Release.64G.sdcard-secure.raw"


def _files3():
    """The Spike 3 release: the Spike 2 one's files with the program in ``spike3/``."""
    files = _official_files()
    files["spike3/game"] = files.pop("game")
    files["spike3/image.bin"] = files.pop("image.bin")
    return files


@pytest.fixture
def both(tmp_path, monkeypatch):
    changed = _files3()
    changed["assets/aa11/scene.assets/0.asset"] = changed["assets/aa11/scene.assets/0.asset"][:-4] + b"mine"
    cards = _cards(tmp_path, monkeypatch, two=("turtles_pro-1_59_0.Release.8G.sdcard.raw", _official_files(), SIDX),
                   three=(CARD3, _files3(), SIDX), changed=("changed.raw", changed, SIDX))
    table = dict([sp.make_release(cards["two"]), sp.make_release(cards["three"])])
    path = str(tmp_path / "prints.json.xz")
    sp.save_table(table, path)
    monkeypatch.setattr(sp, "TABLE_PATH", path)
    return cards, table


def test_one_index_name_on_two_boards_is_two_releases(both):
    cards, table = both
    assert sorted(table) == sorted([SIDX, KEY3])
    assert sp.release_key(KEY3, True) == KEY3 and sp.release_key(SIDX) == SIDX
    assert sp.release_for(SIDX, table, table[KEY3]["files"]) is table[KEY3]
    assert sp.release_for(SIDX, table, table[SIDX]["files"]) is table[SIDX]
    assert len(sp.releases_named(SIDX, table)) == 2


def test_both_boards_cards_read_official_and_a_changed_clip_does_not(both):
    cards, _table = both
    assert sp.check_card(cards["two"])["status"] == "official"
    assert sp.check_card(cards["three"])["status"] == "official"
    got = sp.check_card(cards["changed"], deep=True)
    assert got["status"] == "modified", got
    for name, board, official in (("two", "spike2", True), ("three", "spike3", True), ("changed", "spike3", False)):
        pr = sp.card_print(cards[name])
        assert (pr["board"], pr["official"]) == (board, official), name


def test_a_print_remembered_before_the_table_knew_the_card_is_judged_again(both):
    cards, table = both
    old = dict(sp.card_print(cards["three"]), official=False, label="")
    assert sp.judge_print(old)["official"] is True
    # From before the board was remembered: its print still names the board.
    old.pop("board")
    assert sp.judge_print(old)["official"] is True
    # A changed card remembered without a board could be either: read the card.
    assert sp.judge_print(dict(old, print="not one of ours")) is None


def test_adding_spike3_releases_keeps_every_spike2_entry(both):
    _cards_, table = both
    old = {SIDX: copy.deepcopy(table[SIDX])}
    out = maker.merged(copy.deepcopy(old), {KEY3: copy.deepcopy(table[KEY3])})
    assert out[SIDX] == old[SIDX] and set(out) == {SIDX, KEY3}
    # A newer build of a title takes the place of the older one on its own board only.
    newer = copy.deepcopy(table[KEY3])
    newer["version"] = "1.60.0"
    out = maker.merged(out, {"turtles_pro-1_60_0_spike3.sidx": newer})
    assert set(out) == {SIDX, "turtles_pro-1_60_0_spike3.sidx"} and out[SIDX] == old[SIDX]


@pytest.mark.parametrize("card, key", [(CARD3, KEY3), ("turtles_pro-1_59_0.Release.8G.sdcard.raw", SIDX)])
def test_a_project_is_matched_to_the_board_it_came_from(both, tmp_path, card, key):
    _cards_, table = both
    proj = _project(tmp_path, [_digest(PIC_A), _digest(PIC_B)], rec={"input_name": card, "card_version": "1.59.0"})
    assert sp.project_release(proj, table)[1] is table[key]


def test_a_changed_picture_in_a_spike3_project_is_seen(both, tmp_path):
    _cards_, table = both
    proj = _project(tmp_path, [_digest(PIC_A), _digest(PIC_NEW)],
                    rec={"input_name": CARD3, "card_version": "1.59.0"})
    assert sp.check_project(proj, table)["status"] == "modified"


def test_a_spike3_multi_boot_is_judged_by_its_first_game():
    assert sp._image0_path("pad/img0/%s/logo.png" % FOLDER) == FOLDER + "/logo.png"
    assert sp._image0_path("/%s/logo.png" % FOLDER) == FOLDER + "/logo.png"
    nodes = {"pad/img0/spk/index/x.sidx": 1, "pad/img0/t/a": 2, "pad/img1/spk/index/y.sidx": 3, "pad/images.conf": 4}
    assert sp._spike3_multi_img0(nodes) == {"spk/index/x.sidx": 1, "t/a": 2}
    plain = {"spk/index/x.sidx": 1, "pad/padmode/mode.so": 2}
    assert sp._spike3_multi_img0(plain) is plain


def test_a_write_never_reuses_the_open_cards_name():
    """The own-copies loop once bound each file path to ``src``, the open card, so every Write
    with a mode's own clip or a Full frame clip stopped at ``src.close()``."""
    import ast
    import inspect
    from pinball_decryptor.plugins.stern import spike3_write
    tree = ast.parse(inspect.getsource(spike3_write.write_card))
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.For)]
    assert loops
    assert not [n.lineno for n in loops for t in ast.walk(n.target) if isinstance(t, ast.Name) and t.id == "src"]
