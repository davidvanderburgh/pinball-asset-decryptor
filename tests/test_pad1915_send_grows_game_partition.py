"""PAD-1915 (DoomWalrus666): a Send to his one-game Godzilla card said the build didn't fit the machine's game
partition, though the build grows its own partition to fit and his SD card had room to spare.  A Send changes
files, never partitions, so a build bigger than the machine's game partition was refused outright.

Now a Send short of room there, on a Spike 2 card whose SD card has unused room past its partitions, stops before
anything changes and leaves a question behind: the app asks whether to grow the game partition (the network grow
test cards and multi-boot cards already had, core/testcard_grow.py, now for a one-game card too) and send again.
Said yes, the Send grows the card, waits for the machine to restart, then sends.  When a grow can't help, the
refusal says why (the card already fills the SD card, or would still be too small)."""

import os
import types

from pinball_decryptor.core import remote_send as rs
from pinball_decryptor.core import testcard_grow as tg
from tests.test_testcard_grow import CARD, GROWN, LAYOUT, _Card, _mbr

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
IMAGE = "C:/builds/godzilla_pad.raw"
GAIN = (GROWN[3][1] - LAYOUT[3][1]) * tg.SECTOR          # 5.4 GB on the 8 GB card


def _err(need, free, platform="stern-spike2"):
    e = rs.NoGameRoom("There isn't room on the machine's game partition for this card. Nothing was changed.",
                      need=need, free=free)
    e.platform = platform
    return e


def _one_game_card(**kw):
    return _Card(testcard=False, **kw)


# ---- what the Send says ----------------------------------------------------------------------------------------
def test_a_card_with_room_to_grow_is_offered_the_grow():
    q, more = rs.grow_offer(_one_game_card(), _err(3 << 30, 1 << 30), IMAGE)
    assert more == ""
    assert q.startswith("This build needs 3.0 GB free on the machine's game partition, and it has 1.0 GB.")
    assert "8.0 GB SD card has unused room" in q
    assert "Grow the game partition from 2.0 GB to 7.4 GB, then send godzilla_pad.raw?" in q
    assert "restarts once" in q and "remote access are kept" in q


def test_no_offer_when_a_grow_cannot_help():
    # Spike 3: its game partition is laid out and locked differently
    assert rs.grow_offer(_one_game_card(), _err(3 << 30, 1 << 30, "stern-spike3"), IMAGE) == \
        (None, " Write the card instead.")
    # already fills its SD card
    full = _one_game_card(layout={**LAYOUT, **GROWN, 4: (16248832, 2)}, left="GROWN\n")
    full.sectors[0] = tg.plan(LAYOUT, CARD, _mbr()).sectors[-1][1]
    q, more = rs.grow_offer(full, _err(3 << 30, 1 << 30), IMAGE)
    assert q is None and "already fills the machine's SD card" in more and "bigger SD card" in more
    # grown, still too small
    q, more = rs.grow_offer(_one_game_card(), _err(GAIN + (2 << 30), 1 << 30), IMAGE)
    assert q is None and "Even grown to fill the machine's 8.0 GB SD card" in more
    # no room on the system partition to keep /data and /dump safe meanwhile
    tight = _one_game_card()
    tight.free = lambda mount: 1 << 20
    q, more = rs.grow_offer(tight, _err(3 << 30, 1 << 30), IMAGE)
    assert q is None and "system partition hasn't" in more


def test_only_the_game_partition_asks_for_a_grow():
    big = [types.SimpleNamespace(kind="put", path="/games/x.mp4", size=4 << 30)]
    machine = types.SimpleNamespace(free=lambda mount: 1 << 30)
    try:
        rs._check_games_room(machine, {rs.GAMES: big}, {}, set())
    except rs.NoGameRoom as e:
        assert e.need == (4 << 30) + rs.SPARE and e.free == 1 << 30
        assert "Write the card instead" not in str(e)
    else:
        raise AssertionError("not refused")
    # a multi-boot card's other games (partition 7) can't be grown that way: the old refusal
    try:
        rs._check_games_room(machine, {"/mnt/p7": big}, {}, set())
    except rs.NoGameRoom:
        raise AssertionError("p7 offered a grow")
    except rs.SendError as e:
        assert "Write the card instead" in str(e)


# ---- the run ---------------------------------------------------------------------------------------------------
def _run(monkeypatch, connect, send, **kw):
    monkeypatch.setattr(rs, "send_image", send)
    out, said = {}, []
    pipe = rs.SendPipeline(IMAGE, "192.168.1.50", lambda t, lv="info": said.append(t), lambda i: None,
                           lambda *a: None, lambda ok, s: out.update(ok=ok, summary=s), connect_fn=connect,
                           sleep=lambda s: None, **kw)
    pipe.run()
    return pipe, out, said


def test_a_send_short_of_room_leaves_the_question(monkeypatch):
    def send(image, machine, *a, **k):
        raise _err(3 << 30, 1 << 30)

    card = _one_game_card()
    pipe, out, _said = _run(monkeypatch, lambda a: card, send)
    assert out["ok"] is False and "Nothing was changed" in out["summary"]
    assert pipe.grow_offer.startswith("This build needs 3.0 GB free")
    assert "reboot" not in card.scripts


def test_a_send_that_cannot_grow_says_why(monkeypatch):
    def send(image, machine, *a, **k):
        raise _err(3 << 30, 1 << 30, "stern-spike3")

    pipe, out, _said = _run(monkeypatch, lambda a: _one_game_card(), send)
    assert out["ok"] is False and pipe.grow_offer is None
    assert out["summary"].endswith("Nothing was changed. Write the card instead.")


def test_said_yes_the_send_grows_the_card_then_sends(monkeypatch):
    first = _one_game_card()
    first._boot = "boot-1"
    after = _one_game_card(layout={**LAYOUT, **GROWN})
    after._boot = "boot-2"
    after.sh = lambda script, stdin=b"", timeout=600, check=True: (0, "done\n")
    after.free = lambda mount: 7 << 30
    tries = iter([first, rs.Unreachable("down"), after])

    def connect(address):
        got = next(tries)
        if isinstance(got, Exception):
            raise got
        return got

    sent_to = []

    def send(image, machine, *a, **k):
        sent_to.append(machine)
        return "The machine runs godzilla_pad.raw."

    pipe, out, said = _run(monkeypatch, connect, send, grow_first=True)
    assert out == {"ok": True, "summary": "The machine runs godzilla_pad.raw."}, out
    assert sent_to == [after], "sent to the machine as it came back grown"
    assert first.scripts.index("pause_game") < first.scripts.index("reboot")
    assert any("games partition grows from 2.0 GB to 7.4 GB" in t for t in said)
    assert any("is grown: its games partition has 7.0 GB free" in t for t in said)


def test_the_app_asks_and_sends_again_with_the_grow():
    app = open(os.path.join(ROOT, "pinball_decryptor", "app.py"), encoding="utf-8").read()
    done = app[app.index('self.window.set_status("Send failed")'):]
    done = done[:done.index("return")]
    assert 'getattr(pipe, "grow_offer", None)' in done
    assert 'messagebox.askyesno("Send to machine", offer, icon="warning")' in done
    assert "grow_first=True" in done
    assert "grow_first=grow_first" in app
