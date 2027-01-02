"""PAD-2806: the duel drawn as a race (PAD-2725) is on every platform with Duel, which is Stern Spike 2 alone. A platform
that gets Duel must send the duel in its live score posts, or its race is never drawn; one without it must not list it."""
import importlib
import json
import os
import sys

import pytest

from pinball_decryptor.core import phone_page as PP
from pinball_decryptor.plugins.stern import score_feed as SF

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import parity  # noqa: E402
import support_docs  # noqa: E402

URL = "http://10.0.0.7:9000/s"


def _contract(key, era, mfr):
    """What the Network tab lists for this platform's feed, None for one without a feed of its own."""
    if key == "stern" and era in ("spike2", "spike3"):
        return SF.contract(URL, mfr)
    name = {"spike1": "spike1_score_feed", "sam": "sam_score_feed", "whitestar": "whitestar_score_feed"}.get(era, "score_feed")
    try:
        return importlib.import_module("pinball_decryptor.plugins.%s.%s" % (key, name)).contract(URL)
    except ModuleNotFoundError:
        return None


@pytest.fixture(scope="module")
def platforms():
    """(platform, has Duel, its feed's contract) of every platform in the parity matrix."""
    out, mfrs = [], support_docs._manufacturers()
    for key, era, name, _h, _n in support_docs.PLATFORMS:
        mfr = mfrs[key]
        if hasattr(mfr, "set_era"):
            mfr.set_era(era)
        try:
            out.append((parity.SHORT[name], parity._duel(mfr), _contract(key, era, mfr)))
        finally:
            if hasattr(mfr, "set_era"):
                mfr.set_era("")
    return out


def test_the_race_is_wherever_duel_is(platforms):
    assert [p for p, duel, _c in platforms if duel] == ["Spike 2"]      # another one: its card must say how to see the race
    for name, duel, c in platforms:
        live = (c or {}).get("live") or {}
        fields, events = [f["name"] for f in live.get("fields", ())], [e["name"] for e in live.get("events", ())]
        assert ("duel" in fields, "duel" in events) == (duel, duel), name
        said = [f["what"] for f in live.get("fields", ()) if f["name"] == "event"]
        assert all(("duel" in w) == duel for w in said), name


def test_most_platforms_have_a_feed_to_check(platforms):
    assert {"Spike 2", "Spike 3", "JJP", "Spooky", "PB", "BoF", "CGC", "Pedretti", "SAM"} <= {p for p, _d, c in platforms if c}


def test_spike_3_lists_no_timed_game(platforms):
    by = {p: c for p, _d, c in platforms}
    s2, s3 = by["Spike 2"], by["Spike 3"]
    assert s2 == SF.contract(URL)                                       # Spike 2 sends all there is
    assert "timed" not in json.dumps(s3).lower()
    gone = lambda a, b: {f["name"] for f in a["fields"]} - {f["name"] for f in b["fields"]}     # noqa: E731
    assert gone(s2, s3) == {"minutes"} and gone(s2["live"], s3["live"]) == {"duel", "game_type", "minutes"}
    (kind,) = [f["what"] for f in s3["fields"] if f["name"] == "game_type"]
    assert kind.endswith("(each game offers its own few); null when the machine cannot tell")
    sent = s3["request"].split("\n\n", 1)
    assert json.loads(sent[1]) == json.loads(s3["body"]) and "Content-Length: %d\n" % len(sent[1]) in sent[0]


def test_another_makers_duel_would_be_drawn_the_same():
    """The pairing knows nothing of Stern: the recorded duel under another maker's game name makes the same race."""
    with open(os.path.join(ROOT, "tests", "data", "pad2725_duel.jsonl"), encoding="utf-8") as f:
        posts = [json.loads(line) for line in f if line.strip()]
    now = [0.0]
    board = PP.ScoreBoard(clock=lambda: now[0])
    for at, source, doc in posts:
        now[0] = at
        board.take(source, dict(doc, game="Guns N' Roses 2.01"))
    (r,) = board.duels()
    assert (r["state"], r["sides"][r["winner"]]["name"], r["sides"][r["winner"]]["score"]) == ("won", "DEN", "6606920")
