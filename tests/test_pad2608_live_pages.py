"""PAD-2608: the pages for a TV and a stream: today's best and the champions (core/live_pages.py), the routes and the
wait for news (core/phone_page.py), the app's side (webui/live_host.py) and what the pages load and say."""

import importlib
import json
import os
import re
import threading
import time

import pytest

from pinball_decryptor.core import live_pages as LP, phone_alerts as PA, phone_page as PP
from pinball_decryptor.plugins import proc_modes
from pinball_decryptor.webui import live_host, phone_host
from tests.test_pad2292_phone_page import LOCAL, Hub, _ask, _wait
from tests.test_pad2552_phone_alerts import Net

A, B = "192.168.1.31", "192.168.1.32"
GAME = "Godzilla LE 1.17"
LIVE = PP.LIVE


def report(scores, number=1, game=GAME, **more):
    return dict({"source": "PAD score feed", "game": game, "game_number": number, "players": len(scores), "scores": scores},
                **more)


def high(player, score, initials, number=1, game=GAME):
    return {"source": "PAD score feed", "event": "high_score", "game": game, "game_number": number, "player": player,
            "initials": initials, "score": score}


def live(event, number=1, game=GAME, **more):
    return dict({"source": "PAD score feed", "event": event, "game": game, "game_number": number}, **more)


class Day:
    now = "2026-12-28"

    def __call__(self):
        return self.now


@pytest.fixture
def day():
    return Day()


@pytest.fixture
def records(day):
    return LP.Records(today=day)


def lists(records):
    v = records.view()
    return ([(g["game"], [(p["who"], p["score"]) for p in g["top"]]) for g in v["today"]],
            [(c["game"], c["who"], c["score"], c["day"]) for c in v["champions"]])


# ------------------------------------------------------------------------------------------------ the records
@pytest.mark.parametrize("initials_first", [False, True])
def test_initials_join_their_score_in_either_order(records, initials_first):
    posts = [report([500, 900]), high(2, 900, "DAV")]
    for doc in posts[::-1] if initials_first else posts:
        records.heard(A, doc)
    assert lists(records) == ([("Godzilla LE", [("DAV", "900"), ("", "500")])], [("Godzilla LE", "DAV", "900", Day.now)])


def test_only_the_best_three_of_today_and_the_best_ever(records, day):
    records.heard(A, report([1000], 1), ["Ann"])
    day.now = "2026-12-29"
    assert lists(records)[0] == []                          # midnight went by with no post
    for n, score in enumerate((10, 40, 30, 20), 2):
        records.heard(A, report([score], n))
    assert lists(records) == ([("Godzilla LE", [("", "40"), ("", "30"), ("", "20")])],
                              [("Godzilla LE", "Ann", "1000", "2026-12-28")])


def test_a_game_sent_twice_is_one_game(records, day):
    assert records.heard(A, report([500]))
    assert not records.heard(A, report([500]))
    day.now = "2026-12-29"
    records.heard(A, report([500]))                         # tried again after midnight: still yesterday's
    assert lists(records) == ([], [("Godzilla LE", "", "500", "2026-12-28")])


def test_initials_after_midnight_change_the_champion_and_not_today(records, day):
    records.heard(A, report([500]))
    day.now = "2026-12-29"
    records.heard(A, report([70], 2))
    records.heard(A, high(1, 500, "DAV"))
    assert lists(records) == ([("Godzilla LE", [("", "70")])], [("Godzilla LE", "DAV", "500", "2026-12-28")])


def test_a_restarted_machine_counts_from_one_again(records):
    records.heard(A, report([500]))
    records.heard(A, high(1, 800, "NEW"))                   # the next game 1's, before its report
    records.heard(A, report([800]))
    assert lists(records)[0] == [("Godzilla LE", [("NEW", "800"), ("", "500")])]


def test_two_machines_with_the_same_number_are_two_games(records):
    records.heard(A, report([500]))
    records.heard(B, report([500]))
    assert lists(records)[0] == [("Godzilla LE", [("", "500"), ("", "500")])]


@pytest.mark.parametrize("doc", [
    report([900], challenge="Beat the clock"), report([900], game_type="team"), report([0, 0]), report([900], game=""),
    live("game_end", scores=[900], players=1), live("score", scores=[900]), report([]), report(["9"]), high(1, 900, "DAV")])
def test_what_is_not_a_plain_finished_game_does_not_count(records, doc):
    assert not records.heard(A, doc) and lists(records) == ([], [])


@pytest.mark.parametrize("kind", PA.COUNTED)
def test_game_types_that_count(records, kind):
    assert records.heard(A, report([900], game_type=kind))


def test_kept_and_read_again(records, day):
    records.heard(A, report([500, 2 ** 63]), ["Ann", "Bob"])
    again = LP.Records(json.loads(json.dumps(records.keep())), today=day)
    assert again.view() == records.view() and again.any()
    assert not again.heard(A, report([500, 2 ** 63]), ["Ann", "Bob"])
    again.clear()
    assert not again.any()
    for bad in (None, [], {"x": 1}, {"x": {"today": [], "best": {}}}, {"x": {"title": "X", "best": {"score": -1}, "today": [7]}}):
        assert LP.Records(bad).view() == {"today": [], "champions": []}


def test_the_lists_do_not_grow_without_end(records):
    for n in range(200):
        records.heard(A, report([n + 1], n, "Game %d 1.0" % n))
    assert len(records.keep()) == LP.Records.MOST_TITLES
    v = records.view()
    assert len(v["champions"]) == LP.MOST_CHAMPIONS and v["champions"][0]["game"] == "Game 199"


# ------------------------------------------------------------------------------------------------ the machines
def test_every_machine_with_its_last_end():
    now = [100.0]
    b = PP.ScoreBoard(clock=lambda: now[0])
    b.take(A, live("ball_start", scores=[5, 2 ** 60], players=2, player=2, ball=3))
    b.take(B, report([7], game="Deadpool LE 1.14"))
    one, two = b.all()
    assert (one["source"], one["playing"], one["player"], one["ball"], one["scores"], one["ended"]) == (
        A, True, 2, 3, ["5", str(2 ** 60)], None)
    assert (two["playing"], two["last"], two["ended"]) == (False, ["7"], 0)
    now[0] += 10
    b.take(A, live("game_end", scores=[5, 9], players=2))
    now[0] += 4
    b.take(A, report([5, 9]))                               # the same game's report does not start the time again
    b.take(B, report([7], game="Deadpool LE 1.14"))
    assert [m["ended"] for m in b.all()] == [4, 14]
    now[0] += 5
    b.take(B, report([8], 2, "Deadpool LE 1.14"))
    assert [m["ended"] for m in b.all()] == [9, 0]


# ------------------------------------------------------------------------------------------------ the server
class LiveHub(Hub):
    on = True

    def live_on(self):
        return self.on

    def phone_on(self):
        return False

    def live_text(self):
        return {"lang": "de", "words": {"Champions": "</script><b>"}}

    def live_state(self, machines):
        return {"machines": machines, "today": [], "champions": []}


@pytest.fixture
def served():
    hub = LiveHub()
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    yield hub, server
    server.close()


def test_a_post_wakes_the_pages_at_once(served):
    _hub, server = served
    first = json.loads(_ask(server, "GET", "/live/state?after=0")[1])
    got = {}

    def wait():
        got["doc"] = json.loads(_ask(server, "GET", "/live/state?after=%d" % first["rev"])[1])
        got["at"] = time.monotonic()
    t = threading.Thread(target=wait)
    t.start()
    _wait(lambda: server.news._waiting == 1)
    at = time.monotonic()
    assert _ask(server, "POST", "/scores", live("score", scores=[42], players=1, player=1, ball=1))[0] == 204
    t.join(5)
    assert got["at"] - at < 0.3 and got["doc"]["machines"][0]["scores"] == ["42"] and got["doc"]["rev"] > first["rev"]


def test_closing_lets_the_waiting_go():
    news = PP.News()
    t = threading.Thread(target=news.wait, args=(1, 30))
    t.start()
    _wait(lambda: news._waiting == 1)
    news.close()
    t.join(2)
    assert not t.is_alive() and news.wait(1, 30) == 1


def test_waiting_pages_leave_room_for_the_machines(served, monkeypatch):
    _hub, server = served
    monkeypatch.setattr(PP, "MOST_WAITING", 3)
    rev = server.news.wait(0, 0)
    waiting = [threading.Thread(target=_ask, args=(server, "GET", "/live/state?after=%d" % rev)) for _ in range(3)]
    for t in waiting:
        t.start()
    _wait(lambda: server.news._waiting == 3)
    at = time.monotonic()
    assert _ask(server, "GET", "/live/state?after=%d" % rev)[0] == 200          # one too many: answered, not kept
    assert time.monotonic() - at < 1
    assert _ask(server, "POST", "/scores", report([1]))[0] == 204
    for t in waiting:
        t.join(3)
    assert PP.MOST_WAITING < PP.MOST_CONNECTIONS / 2


def test_turned_off_while_a_page_waits(served):
    hub, server = served
    got = []
    t = threading.Thread(target=lambda: got.append(_ask(server, "GET", "/live/state?after=1")[0]))
    t.start()
    _wait(lambda: server.news._waiting == 1)
    hub.on = False
    server.news.tell()
    t.join(3)
    assert got == [404]


def test_the_routes_and_who_may_ask(served):
    hub, server = served
    files = ["/live/" + n for n in list(PP.LIVE_FILES) + list(PP.SHARED)]
    for path in ["/tv", "/overlay", "/overlay?machine=192.168.1.31", "/live/state"] + files:
        assert _ask(server, "GET", path, key="")[0] == 200, path
        assert _ask(server, "GET", path, key="", Host="evil.example")[0] == 403, path
        assert _ask(server, "GET", path, key="", Origin="http://evil.example")[0] == 403, path
    status, _body, headers = _ask(server, "GET", "/", key="")
    assert status == 302 and headers["Location"] == "/tv"
    for path in ("/live/tv.html", "/live/../phone/phone.js", "/live/", "/night", "/p"):
        assert _ask(server, "GET", path, key="")[0] == 404, path
    assert b"</script><b>" not in _ask(server, "GET", "/tv", key="")[1]
    hub.on = False
    for path in ["/tv", "/overlay", "/live/state"] + files:
        assert _ask(server, "GET", path, key="")[0] == 404, path


def test_open_screens_are_counted_by_page(served):
    server = served[1]
    server.screen_seen("192.168.1.77", "live")
    server.screen_seen("192.168.1.77")
    server.screen_seen("192.168.1.78", "live")
    server.screen_seen("127.0.0.1", "live")
    assert (server.screens("live"), server.screens()) == (2, 1)


# ------------------------------------------------------------------------------------------------ every maker's own posts
def _maker(name):
    if name in ("ap", "dp"):
        return proc_modes.score_feed(name)
    return importlib.import_module("pinball_decryptor.plugins.%s.score_feed" % name)


@pytest.mark.parametrize("name", ["stern", "jjp", "spooky", "bof", "pb", "cgc", "ap", "dp"])
def test_each_makers_posts_draw(name, records):
    m, b = _maker(name), PP.ScoreBoard()
    # a challenge or team game has rules of its own, so the lists leave it out: ask with an ordinary one
    sample, now = dict(m.SAMPLE, game_type="", challenge=""), m.LIVE_SAMPLE
    assert b.take(A, now)
    one = b.all()[0]
    assert one["playing"] and one["scores"] == [str(s) for s in now["scores"]] and one["player"] == now["player"]
    assert one["ball"] == now["ball"] and one["game"]
    assert b.take(A, sample)
    records.heard(A, sample)
    assert b.all()[0]["last"] == [str(s) for s in sample["scores"]]
    assert lists(records)[1][0][2] == str(max(sample["scores"]))


def test_spike1s_relay_posts_draw(records):
    from pinball_decryptor.plugins.stern import spike1_score_feed as S1F
    b = PP.ScoreBoard()
    doc = S1F.SAMPLE
    assert b.take(A, doc) and records.heard(A, doc)
    assert b.all()[0]["last"] == [str(s) for s in doc["scores"]] and b.all()[0]["ended"] == 0


def test_the_makers_are_those_with_a_score_feed():
    import scripts.parity as parity
    makers = parity.support_docs._manufacturers()
    asked = 0
    for key, era, name, _heading, _note in parity.support_docs.PLATFORMS:
        mfr = makers[key]
        if hasattr(mfr, "set_era"):
            mfr.set_era(era)
        try:
            assert LP.offered(mfr) == bool(parity._score_feed(mfr)), name
            asked += LP.offered(mfr)
        finally:
            if hasattr(mfr, "set_era"):
                mfr.set_era("")
    assert asked >= 5


# ------------------------------------------------------------------------------------------------ the app's side
@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_host.config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(phone_host.PhoneHost, "port", 0)
    monkeypatch.setattr(phone_host.PhoneHost, "bind", "127.0.0.1")
    monkeypatch.setattr(phone_host.PhoneHost, "refresh", lambda self: None)
    monkeypatch.setattr(phone_host.machine_scan, "local_addresses", lambda: ["192.168.1.20"])
    monkeypatch.setattr(phone_host.phone_firewall, "check", lambda *a: ("", False))
    made = []

    def make():
        made.append(phone_host.PhoneHost(Net()))
        made[-1].addresses = ["192.168.1.20"]
        return made[-1]
    yield make
    for h in made:
        h.alerts.sender.close()
        h.close()


def test_on_and_off_with_the_links(host):
    h = host()
    assert not h.serving() and h.live.link("tv") == ""
    h.live.do("turn", True)
    _wait(lambda: h.address())
    port = h.server.port
    assert h.live.link("tv") == "http://192.168.1.20:%d/tv" % port
    h.live.do("pick", A)
    assert h.live.link("overlay") == "http://192.168.1.20:%d/overlay?machine=%s" % (port, A)
    assert h.live.do("copy", "overlay") and h.net.copied[-1]["text"] == h.live.link("overlay")
    assert not h.live.do("copy", "../p") and not h.live.do("open", "p") and not h.live.do("nothing")
    h.live.do("pick", "x\" onload=")
    assert h.live.machine == ""
    assert _ask(h.server, "GET", "/night")[0] == 404 and _ask(h.server, "GET", "/tv")[0] == 200
    h.live.do("turn", False)
    assert h.server is None and not h.serving()


def test_a_post_reaches_the_page_the_file_and_the_next_start(host, monkeypatch):
    h = host()
    h.live.do("turn", True)
    assert _ask(h.server, "POST", "/scores", report([500, 900], names=["Ann", "Bob"]))[0] == 204
    assert _ask(h.server, "POST", "/scores", high(2, 900, "BOB"))[0] == 204
    doc = json.loads(_ask(h.server, "GET", "/live/state?after=0")[1])
    assert doc["machines"][0]["game"] == "Godzilla LE" and doc["machines"][0]["last"] == ["500", "900"]
    assert doc["champions"][0]["who"] == "BOB"
    _wait(lambda: os.path.exists(live_host.settings_path()) and "BOB" in open(live_host.settings_path(), encoding="utf-8").read())
    again = host()
    assert again.live.on and again.live.records.view()["champions"][0]["who"] == "BOB"
    monkeypatch.setattr(live_host.compat.messagebox, "askyesno", lambda *a, **k: False)
    assert not h.live.do("clear") and h.live.records.any()
    monkeypatch.setattr(live_host.compat.messagebox, "askyesno", lambda *a, **k: True)
    assert h.live.do("clear") and not h.live.records.any()


def test_off_means_nothing_is_kept(host):
    h = host()
    h.score_posted(A, report([500]))
    assert not h.live.records.any()


def test_a_file_that_cant_be_read_is_put_aside(host):
    with open(live_host.settings_path(), "w", encoding="utf-8") as f:
        f.write("{nope")
    assert not host().live.on and os.path.exists(live_host.settings_path() + ".bad")


# ------------------------------------------------------------------------------------------------ what the pages load and say
def _read(name):
    with open(os.path.join(LIVE, name), encoding="utf-8") as f:
        return f.read()


def test_the_pages_say_only_what_is_translated():
    said = set()
    for name in ("live.js", "tv.js", "overlay.js", "topper.js"):
        said |= set(re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', _read(name)))
    assert said == set(PP.LIVE_TEXT) - (set(PP.RACE_TEXT) - said)        # those: duelrace.js, tests/test_pad2725_duel_race.py


def test_the_pages_keep_to_the_rules_of_their_header():
    for name in ("tv.html", "overlay.html"):
        text = _read(name)
        assert not re.search(r"\son\w+=|\sstyle=|<style|<script(?![^>]*(src=|application/json))", text)
        for path in re.findall(r'(?:src|href)="(/live/[^"]+)"', text):
            assert path[len("/live/"):] in {**PP.LIVE_FILES, **PP.SHARED}
    for name in ("live.js", "tv.js", "overlay.js", "topper.js"):
        text = _read(name)
        assert "innerHTML" not in text                      # names come from the network
        for path in re.findall(r'from "\./([^"]+)"', text):
            assert path in PP.LIVE_FILES or path in PP.SHARED


def test_the_overlay_has_no_background_and_never_stops():
    assert re.search(r"html, body \{[^}]*background: transparent", _read("overlay.css"))
    assert "document.hidden" not in _read("overlay.js") + _read("live.js")
    assert "Can't reach" not in _read("overlay.js")


# ------------------------------------------------------------------------------------------------ Try it
def test_try_it_of_code_modes_alone_carries_the_feed(tmp_path, monkeypatch):
    """A project of blocks or code modes only: its Try it makes no Write's set, and took the feed off with it."""
    from pinball_decryptor.plugins.stern import mode_tryit as MT, mode_write as MW, score_feed as SF, title_reader as TR
    project, stage = tmp_path / "project", tmp_path / "stage"
    project.mkdir()
    stage.mkdir()
    prof = object()
    monkeypatch.setattr(TR, "game_program", lambda card: ("godzilla_le", "1.17", b"\x7fELF"))
    monkeypatch.setattr(SF, "project_title", lambda p, probe=False: prof)
    plan = MW.ModePlan(project=str(project), profile=prof, port="", build=None)
    monkeypatch.setattr(MW, "feed_plan", lambda p, elf, pr: plan)
    wrote = []
    monkeypatch.setattr(MW, "feed_into", lambda pl, elf, scratch, url, only, lights=None: (
        wrote.append((elf, scratch, url, only)), pl.lines.append("score feed: on")))
    assert MT.feed_into_stage(str(project), "card.raw", str(stage)) == [] and not wrote       # off: nothing
    SF.save(str(project), True, "http://192.168.1.20:8765/scores")
    assert MT.feed_into_stage(str(project), "card.raw", str(stage)) == ["score feed: on"]
    assert wrote == [(b"\x7fELF", str(stage), "http://192.168.1.20:8765/scores", False)]

    def no(*a):
        raise MW.ModeWriteError("no port.")
    monkeypatch.setattr(MW, "feed_plan", no)                                                  # said, never a stop
    assert MT.feed_into_stage(str(project), "card.raw", str(stage)) == ["the score feed is left out of this run: no port"]
