"""PAD-2738: the Split Flipper Battle's bot beside the Modes tab's: one of them has the emulator at a time."""
import os
import sys
import threading

import pytest

pytest.importorskip("aiohttp")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_pad2665_balance import open_mode, preview_on, ramps, web_app  # noqa: E402,F401

from pinball_decryptor.webui import battle_bot  # noqa: E402


class Page:
    cancelled = 0

    def cancel(self):
        self.cancelled += 1


def playing(w, monkeypatch, tmp_path, tab):
    """The battle's bot, as it is right after the button."""
    opts = tab.window.service("playopts")
    from pinball_decryptor.plugins.stern import split_battle as SB
    cfg = {"on": True, "tournament": False, "n_rounds": 3}
    monkeypatch.setattr(SB, "problems", lambda _c: [])
    monkeypatch.setattr(SB, "port_shots", lambda _p: [])
    monkeypatch.setattr(opts, "_battle_cfg", lambda: (str(tmp_path), cfg))
    monkeypatch.setattr(opts, "_battle_game", lambda _p: ("", ""))
    monkeypatch.setattr(battle_bot.BattleBot, "_work", lambda self, job: None)
    monkeypatch.setattr(battle_bot, "BattlePage", lambda _t: Page())
    assert opts.bot.start(1, "normal", ["average", "average"], False)
    return opts.bot


def test_the_battle_keeps_the_other_bot_and_saved_modes_out_and_stops(tmp_path, preview_on, monkeypatch):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        bot = playing(w, monkeypatch, tmp_path, tab)
        assert w.chips() == {"battle": "work"}
        assert not w.call("modes.bot_start", 4, "average", False)
        assert not w.call("modes.bot_balance", 50, "average")
        live = {"blocks": {"dirty": [], "working": False}}
        sent = []
        monkeypatch.setattr(tab, "_live_blocks_work", lambda lv: sent.append(lv))
        tab._live_blocks_kick(live, slug)
        assert live["blocks"] == {"dirty": [slug], "working": False} and not sent       # it waits
        bot._bot["tried"] = True
        bot.bot_stop()
        assert bot._bot["stop"] and bot._bot["state"] == "stopping" and bot._bot["page"].cancelled == 1
        bot._bot_close()
        bot._bot["state"] = "stopped"
        tab._live_blocks_kick(live, slug)
        assert live["blocks"]["working"]
        for t in threading.enumerate():
            if t.name == "modes-liveblocks":
                t.join(5)
        assert sent
