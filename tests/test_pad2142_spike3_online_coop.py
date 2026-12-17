"""PAD-2142: ONLINE CO-OP in a Spike 3 card's operator menu, and every row rows_wanted lists reaching spike3_menu.plan."""
import json
import os

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import online_coop as OC
from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes

URL = "http://203.0.113.10:8090/"


def _project(tmp_path, ticked=True, url=URL):
    project = str(tmp_path / "project")
    os.makedirs(project, exist_ok=True)
    online = {"on": True, "url": url, "campaign": "Spring", "team": "Everyone", "machine": "Arcade1", "key": ""}
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"online_coop": online, "service_menu": {"on": ["online_coop"] if ticked else []}}, f)
    return project


@pytest.fixture
def feed(monkeypatch):
    got = {"url": URL}
    monkeypatch.setattr(spike3_modes, "feed_wanted", lambda project, real_card=True: (got["url"], object()))
    return got


def test_row_asked_when_ticked_set_up_and_fed(tmp_path, feed):
    project = _project(tmp_path)
    assert spike3_menu.online_row_asked(project)
    rows = spike3_menu.rows_wanted(project)
    assert (MS.ONLINE_COOP, 2, (), {"default": 2, "help_text": OC.MENU_HELP, "onoff": True}) in rows


def test_row_left_out_unticked(tmp_path, feed):
    assert not spike3_menu.online_row_asked(_project(tmp_path, ticked=False))


def test_row_left_out_without_the_campaigns_feed(tmp_path, feed):
    feed["url"] = ""
    assert not spike3_menu.online_row_asked(_project(tmp_path))
    feed["url"] = "http://203.0.113.11:8090/"
    assert not spike3_menu.online_row_asked(_project(tmp_path))


def test_help_fits_the_machine():
    assert len(OC.MENU_HELP) <= 63


def test_plan_asks_for_every_row(tmp_path, monkeypatch):
    """spike3_menu.plan grows the rows rows_wanted lists, GAME DIFFICULTY and SAVED PROGRESS among them."""
    rows = [(MS.DIFFICULTY, 5, ()), (MS.SAVED_PROGRESS, 2, ()), (MS.ONLINE_COOP, 2, ())]
    monkeypatch.setattr(spike3_menu, "rows_wanted", lambda project: list(rows))
    monkeypatch.setattr(spike3_menu, "editions_wanted", lambda project, log: [])
    monkeypatch.setattr(spike3_modes, "card_state", lambda reader: ("stock", "/games/game.elf"))
    monkeypatch.setattr(spike3_modes, "game_program", lambda reader, target: 1)
    seen = {}

    class Reader:
        def read_file_bytes(self, node):
            return b"\0" * 16

    def grow(raw, wanted):
        seen["wanted"] = wanted
        return raw, [type("S", (), {"key": k, "live": 0x1000 + i, "where": "x", "values": 2, "help": ""})()
                     for i, (k, *_r) in enumerate(wanted)], {}
    monkeypatch.setattr(spike3_menu, "grow", grow)
    plan = spike3_menu.plan(str(tmp_path), Reader(), str(tmp_path / "w"), log=lambda *a, **k: None)
    assert [w[0] for w in seen["wanted"]] == [MS.DIFFICULTY, MS.SAVED_PROGRESS, MS.ONLINE_COOP]
    assert plan.live(MS.ONLINE_COOP) == 0x1002 and plan.live(MS.SAVED_PROGRESS) == 0x1001


def test_every_row_has_its_words():
    """A row that cannot go on is said, and one that does is said too, in the plain style."""
    for key in (MS.SAVED_PROGRESS, MS.ONLINE_COOP):
        assert key in spike3_menu._LEFT
    import inspect
    assert "to start with" not in inspect.getsource(spike3_menu)


def test_feed_carries_the_row(tmp_path, monkeypatch):
    """The ONLINE CO-OP row's live value goes in scorefeed.cfg as Spike 2's does."""
    from pinball_decryptor.plugins.stern import mode_write as MW, score_feed as SF
    project = _project(tmp_path)
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "")
    monkeypatch.setattr(SF, "live_wanted", lambda project: False)
    monkeypatch.setattr(SF, "cfg_text", lambda *a, **k: "url %s\n" % URL)
    res = type("R", (), {"project": project, "profile": None, "lines": []})()
    MW.feed_into(res, b"", str(tmp_path / "s"), URL, only=True, online_setting=0x4321)
    with open(res.scorefeed_file, encoding="utf-8") as f:
        text = f.read()
    assert "online Spring\n" in text and "online_row 0x00004321\n" in text
