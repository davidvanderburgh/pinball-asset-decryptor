"""PAD-2293: the Mode boards card on the Network tab: keeping a board, inviting, joining, leaving; and that no machine's
key reaches the page or the log."""
import json
import os

import pytest

from pinball_decryptor.plugins import mode_boards as MB
from pinball_decryptor.webui import compat
from tests.webui_harness import web_app

URL = "http://203.0.113.10:8091/"


def _boards(w):
    w.drain()
    return w.state("network")["boards"]


def _dot(w):
    return next(x for x in w.state("network")["subs"] if x["key"] == "feed")["on"]


@pytest.fixture
def godzilla(tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    from tests.test_webui_modes import _card_project, _project
    proj = _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw")
    MP.save(proj, "rush", MP.ModeSpec(name="KAIJU RUSH", title="godzilla_le"))
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, proj)
        w.call("network.open_sub", "feed")
        w.drain()
        yield w, str(proj), tmp_path


def _keys(path):
    with open(path, encoding="utf-8") as f:
        return [m["key"] for m in json.load(f)["machines"]]


def test_one_owner_keeps_a_board_and_another_joins_it(godzilla):
    w, proj, tmp = godzilla
    b = _boards(w)
    assert b["joined"] == [] and b["own"] is None and b["modes"] == ["KAIJU RUSH"] and _dot(w) is False
    board, invite = str(tmp / "board.json"), str(tmp / "invite.json")
    assert w.call("network.boards_start", "KAIJU RUSH", "https://boards.example/", board) is False      # said why
    assert _boards(w)["kind"] == "err" and not os.path.exists(board)
    assert w.call("network.boards_start", "KAIJU RUSH", URL, board) is True
    assert w.call("network.boards_invite", "Shop Godzilla", invite) is True
    assert w.call("network.boards_invite", "shop godzilla", str(tmp / "again.json")) is False           # on it already
    assert w.call("network.boards_invite", "Dave", board) is False                                      # not over the board
    assert w.call("network.boards_join_own", "My Godzilla") is True
    b = _boards(w)
    assert b["own"]["machines"] == ["Shop Godzilla", "My Godzilla"] and board in b["own"]["server"]
    assert [(j["machine"], j["ok"]) for j in b["joined"]] == [("My Godzilla", True)] and _dot(w) is True
    assert w.call("network.boards_join", board) is False                                                # not an invite
    assert w.call("network.boards_join", invite) is True                                                # takes its place
    assert [j["machine"] for j in _boards(w)["joined"]] == ["Shop Godzilla"]
    keys, page = _keys(board), json.dumps(w.state("network"))
    assert len(keys) == 2 and not any(k in page for k in keys)
    assert w.call("network.boards_leave", b["joined"][0]["id"]) is True
    assert _boards(w)["joined"] == [] and _dot(w) is False


def test_a_machine_comes_off_only_when_said_yes_to(godzilla, monkeypatch):
    w, proj, tmp = godzilla
    board = str(tmp / "board.json")
    w.call("network.boards_start", "KAIJU RUSH", URL, board)
    w.call("network.boards_invite", "Dave", str(tmp / "i.json"))
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: False)
    assert w.call("network.boards_remove", "Dave") is False and len(_keys(board)) == 1
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: True)
    assert w.call("network.boards_remove", "Dave") is True and _keys(board) == []
    w.call("network.boards_close")
    assert _boards(w)["own"] is None
    assert w.call("network.boards_open", board) is True and _boards(w)["own"]["machines"] == []


def test_an_edited_mode_is_said_beside_its_board(godzilla):
    from pinball_decryptor.plugins.stern import mode_boards as SB, mode_project as MP
    w, proj, tmp = godzilla
    w.call("network.boards_start", "KAIJU RUSH", URL, str(tmp / "board.json"))
    w.call("network.boards_join_own", "Mine")
    MP.save(proj, "rush", MP.ModeSpec(name="KAIJU RUSH", title="godzilla_le", seconds=77))
    w.run(lambda: w.window.service("network")._publish_boards())
    b = _boards(w)
    assert b["joined"][0]["ok"] is False and "different rules" in b["joined"][0]["why"]
    assert b["own"]["others"] == ["KAIJU RUSH"]
    assert w.call("network.boards_allow", "KAIJU RUSH") is True
    assert len(MB.load_board(str(tmp / "board.json"))["rules"]) == 2 and SB.load(proj)["boards"]


@pytest.mark.parametrize("maker", ["jjp", "spooky", "pb", "bof", "ap", "dp"])
def test_every_maker_with_a_feed_keeps_boards_with_its_modes(maker, monkeypatch, tmp_path):
    import importlib
    from pinball_decryptor.plugins import proc_modes as PM
    from pinball_decryptor.webui.tabs.network_boards import BoardsCard
    SF = (next(PM.score_feed(k) for k in (maker,)) if maker in ("ap", "dp")
          else importlib.import_module("pinball_decryptor.plugins.%s.score_feed" % maker))
    kept = {}
    monkeypatch.setattr(SF._F, "boards_load", lambda label: MB.normal(kept.get(label)))
    monkeypatch.setattr(SF._F, "boards_save", lambda label, s: kept.__setitem__(label, s))
    monkeypatch.setattr(SF._F, "boards_modes", lambda label: [MB.mode("rush", "RUSH", "a" * 16)])

    class Card(BoardsCard):
        def __init__(self):
            self.state, self.window = {}, self

        def service(self, _ns):
            return self

        def _title_feed(self):
            return SF, "a title 1.0"

        def set(self, **kw):
            self.state.update(kw)

        def _publish_feed(self):
            pass
        refresh_subs = _publish_feed
    c = Card()
    assert c.boards_start("RUSH", URL, str(tmp_path / "b.json")) and c.boards_join_own("Mine")
    assert c.state["boards"]["joined"][0]["ok"] and list(kept) == ["a title 1.0"]
