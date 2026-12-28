"""PAD-2552: phone alerts. What is worth a notice, sending it, and the server's routes with only the alerts on. Nothing
here reaches ntfy.sh: the sender gets a stand-in, or a server on this computer."""

import http.server
import json
import logging
import threading
import types
import urllib.error
import urllib.request

import pytest

from pinball_decryptor.core import champion_photos, machine_history, phone_alerts as PA, phone_page, play_stats
from pinball_decryptor.webui import alerts_host

AT = "192.168.1.50"
JAWS = "Jaws Premium/LE 1.02"


class Table:
    """A watcher with a clock of its own, and the machine that posts to it."""

    def __init__(self, known=None, mine=("DAV", "David")):
        self.now, self.told = 1000.0, []
        self.w = PA.Watcher(self.told.append, known, lambda: self.now)
        self.w.start_names(mine)

    def report(self, number, scores, names=None, game=JAWS, **more):
        doc = dict({"source": "PAD score feed", "v": 1, "game": game, "game_number": number, "game_type": "standard",
                    "scores": scores}, **more)
        if names:
            doc["names"] = names
        self.w.heard(AT, doc)

    def high(self, number, player, initials, score, game=JAWS):
        self.w.heard(AT, {"source": "PAD score feed", "v": 1, "event": "high_score", "game": game, "game_number": number,
                          "player": player, "initials": initials, "score": score})

    def ask(self, mode="table", game=JAWS):
        self.w.asked(AT, game, mode)

    def wait(self, seconds):
        for _ in range(int(seconds)):
            self.now += 1
            self.w.tick()

    def new(self):
        out = [(n["title"], n["text"]) for n in self.told]
        del self.told[:]
        return out


def mine_first(t, score=100_000):
    t.ask()
    t.report(1, [score], ["David"])
    t.wait(6)
    assert t.new() == []


@pytest.mark.parametrize("high_first", [False, True])
def test_a_beaten_score_is_one_notice_whichever_post_comes_first(high_first):
    t = Table()
    mine_first(t)
    if high_first:
        t.high(2, 1, "ABC", 123_456)
        t.wait(1)
        t.report(2, [123_456])
    else:
        t.report(2, [123_456])
        t.wait(40)                                          # still entering initials: it may be the owner
        assert t.new() == []
        t.high(2, 1, "ABC", 123_456)
    t.ask()
    t.wait(30)
    assert t.new() == [("Your score on Jaws Premium/LE was beaten", "ABC got 123,456. Your best is 100,000.")]


def test_it_is_told_once_until_the_owner_is_back_on_top():
    t = Table()
    mine_first(t)
    t.report(2, [200_000], ["Ann"])
    t.wait(6)
    assert len(t.new()) == 1
    t.report(3, [300_000], ["Ann"])
    t.wait(6)
    assert t.new() == []
    t.report(4, [400_000], ["David"])
    t.report(5, [500_000], ["Ann"])
    t.wait(6)
    assert [n[1] for n in t.new()] == ["Ann got 500,000. Your best is 400,000."]


def test_the_owners_own_game_is_not_a_beaten_score():
    t = Table()
    mine_first(t)
    t.report(2, [150_000])
    t.wait(20)
    t.high(2, 1, "dav", 150_000)
    t.wait(6)
    assert t.new() == [("New high score on Jaws Premium/LE", "dav got 150,000.")]
    assert t.w.keep()["jaws"]["best"] == 150_000


def test_a_player_nobody_named():
    t = Table()
    mine_first(t)
    t.report(2, [150_000])
    t.wait(3)
    t.ask()                                                 # between games, and no initials were asked for
    t.wait(6)
    assert t.new() == [("Your score on Jaws Premium/LE was beaten",
                        "A player with no name got 150,000. Your best is 100,000.")]


def test_a_machine_that_never_asks_again_is_not_waited_for_for_ever():
    t = Table()
    mine_first(t)
    t.report(2, [150_000])
    t.wait(PA.MOST_WAIT + 2)
    assert len(t.new()) == 1


@pytest.mark.parametrize("who, then", [("ABC", []), ("DAV", [("New high score on Jaws Premium/LE", "DAV got 150,000.")])])
def test_initials_after_the_notice_are_news_only_when_they_are_the_owners(who, then):
    t = Table()
    mine_first(t)
    t.report(2, [150_000])
    t.wait(57)                                              # on the phone within a minute
    assert len(t.new()) == 1
    t.high(2, 1, who, 150_000)
    t.wait(10)
    assert t.new() == then
    assert t.w.keep()["jaws"]["best"] == (150_000 if then else 100_000)


def test_high_scores_of_one_game_are_one_notice():
    t = Table(mine=())
    t.ask()
    t.report(7, [5000, 9000, 7000])
    for player, who, score in ((1, "AAA", 5000), (2, "BBB", 9000), (3, "CCC", 7000)):
        t.high(7, player, who, score)
    t.wait(30)
    assert t.new() == [("New high score on Jaws Premium/LE", "BBB got 9,000. 2 more players made the list too.")]


def test_a_repeated_post_is_not_a_second_notice():
    t = Table(mine=())
    for _ in range(3):
        t.report(7, [5000])
        t.high(7, 1, "AAA", 5000)
        t.wait(10)
    assert len(t.new()) == 1


def test_a_restarted_machine_counts_from_one_again():
    t = Table()
    mine_first(t)
    t.report(1, [250_000], ["Ann"])
    t.wait(6)
    assert len(t.new()) == 1


def test_a_machine_that_cannot_read_its_list_is_told_by_the_best_seen():
    t = Table(mine=())
    t.ask("ask")
    t.report(1, [5000], ["Ann"])
    t.wait(6)
    assert t.new() == []                                    # the first game is only what the others are held against
    t.report(2, [4000], ["Ann"])
    t.report(3, [6000], ["Bob"])
    t.wait(6)
    assert t.new() == [("New best score on Jaws Premium/LE", "Bob got 6,000. The best before it was 5,000.")]


@pytest.mark.parametrize("more", [{"game_type": "challenge"}, {"game_type": "team"}, {"game_type": "cooperation"},
                                  {"event": "score"}, {"event": "game_end"}, {"source": "someone else"},
                                  {"scores": []}, {"scores": [-5]}, {"scores": "9"}, {"scores": [True]}])
def test_posts_that_are_no_finished_game_of_the_owners_rivals(more):
    t = Table()
    mine_first(t)
    t.report(2, **{**{"scores": [900_000], "names": ["Ann"]}, **more})
    t.wait(200)
    assert t.new() == []


def test_the_kinds_can_be_left_out():
    t = Table()
    mine_first(t)
    t.w.beaten = False
    t.report(2, [200_000], ["Ann"])
    t.high(2, 1, "ANN", 200_000)
    t.wait(6)
    assert [n[0] for n in t.new()] == ["New high score on Jaws Premium/LE"]
    t.w.high = False
    t.report(3, [300_000], ["Ann"])
    t.high(3, 1, "ANN", 300_000)
    t.wait(6)
    assert t.new() == []


def test_the_bests_live_through_a_restart_of_the_app():
    t = Table()
    mine_first(t)
    u = Table(json.loads(json.dumps(t.w.keep())))
    u.report(2, [200_000], ["Ann"])
    u.wait(6)
    assert len(u.new()) == 1


@pytest.mark.parametrize("known", [None, [], {"jaws": 5}, {"jaws": {"best": "x", "top": -1}}, {5: {}}])
def test_a_damaged_file_starts_over(known):
    t = Table(known)
    mine_first(t)
    assert PA.Problems(known).found("m", []) == []


def test_other_names_forget_the_old_ones_bests():
    t = Table()
    mine_first(t)
    t.w.set_names(["Ann"])
    t.report(2, [200_000], ["Bob"])
    t.wait(6)
    assert t.new() == []


def test_the_recorded_games_give_the_first_best(monkeypatch, tmp_path):
    monkeypatch.setattr(machine_history, "root", lambda: str(tmp_path))
    (tmp_path / "m1").mkdir()
    games = [{"title": "jaws_le", "finished": True, "scores": [700, 900], "seats": [("", ""), ("", "")],
              "who": {"1": ["", "DAV", ""], "2": ["", "ANN", ""]}},
             {"title": "jaws_le", "finished": False, "scores": [5000], "seats": [("", "")], "who": {"1": ["", "DAV", ""]}}]
    monkeypatch.setattr(play_stats, "recordings", lambda mid: ([], 0))
    monkeypatch.setattr(play_stats, "_games", lambda mid, recs: games)
    bests = play_stats.best_scores(["dav"])
    assert list(bests.values()) == [700]
    t = Table()
    t.w.learn(bests)
    t.report(1, [800], ["Ann"])
    t.wait(6)
    assert [n[1] for n in t.new()] == ["Ann got 800. Your best is 700."]


def test_names_are_read_as_typed():
    assert PA.names_in(" DAV, David ;dav,,\n Mom ") == ["DAV", "David", "Mom"]
    assert PA.names_in(None) == []


# ---------------------------------------------------------------------------------------- the machine check
def finding(title, level, rule="switch"):
    return {"rule": rule, "title": title, "level": level, "whose": "", "seen": "", "means": ""}


def test_a_problem_is_news_once_and_again_when_it_is_worse_or_back():
    p = PA.Problems()
    a, b, note = finding("Node 8 is gone", 2), finding("Node 9 is gone", 3), finding("A small thing", 1)
    assert p.found("m", [b, a, note]) == [b, a]
    assert p.found("m", [b, a, note]) == []
    p = PA.Problems(json.loads(json.dumps(p.keep())))
    assert p.found("m", [dict(a, level=3), b]) == [dict(a, level=3)]
    assert p.found("m", [b]) == []
    assert p.found("m", [b, a]) == [a]
    assert p.found("other", [b]) == [b]


def test_the_problem_notice():
    n = PA.problem_notice("Jaws LE", [finding("Node 8 is gone", 3), finding("x", 2), finding("y", 2)])
    assert n["title"] == "Jaws LE needs a look"
    assert n["text"] == "Node 8 is gone. And 2 more problems. Check this machine in PAD says more."


# ---------------------------------------------------------------------------------------- sending
NOTICE = {"title": "Your score was beaten", "text": "ABC got 5.", "tag": "trophy"}


class Ntfy:
    """A stand-in for the service on this computer."""

    def __init__(self, *codes):
        self.codes, self.got = list(codes), []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):                              # noqa: N802
                outer.got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(outer.codes.pop(0) if outer.codes else 200)
                self.end_headers()

            def log_message(self, *a):
                pass
        self.s = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/" % self.s.server_port
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.s.shutdown()
        self.s.server_close()


def send(ntfy, topic, n=1, **more):
    said, done = [], threading.Event()

    def on(ok, why, notice):
        said.append((ok, why))
        if len(said) == n:
            done.set()
    s = PA.Sender(on, send=lambda t, notice: PA.post(t, notice, ntfy.url), retry_after=(0.01, 0.01), **more)
    for _ in range(n):
        assert s.put(topic, NOTICE)
    assert done.wait(20)
    s.close()
    return said


def test_what_the_service_gets():
    topic = PA.new_topic()
    assert PA.TOPIC.fullmatch(topic) and topic != PA.new_topic()
    with Ntfy() as ntfy:
        assert send(ntfy, topic) == [(True, "")]
        assert ntfy.got == [("/", {"topic": topic, "title": NOTICE["title"], "message": NOTICE["text"],
                                   "tags": ["trophy"], "priority": 4})]


def test_a_busy_service_is_asked_again_and_a_refusal_is_not(caplog):
    caplog.set_level(logging.DEBUG)
    topic = PA.new_topic()
    with Ntfy(503, 429, 200) as ntfy:
        assert send(ntfy, topic) == [(True, "")] and len(ntfy.got) == 3
    with Ntfy(403) as ntfy:
        (ok, why), = send(ntfy, topic)
        assert not ok and "403" in why and len(ntfy.got) == 1
    ntfy = types.SimpleNamespace(url="http://127.0.0.1:9/")
    (ok, why), = send(ntfy, topic)
    assert not ok and why and topic not in why
    assert topic not in caplog.text


def test_no_more_than_so_many_an_hour(monkeypatch):
    monkeypatch.setattr(PA, "MOST_AN_HOUR", 2)
    with Ntfy() as ntfy:
        said = send(ntfy, PA.new_topic(), n=3)
        assert [ok for ok, _ in said] == [True, True, False] and len(ntfy.got) == 2


# ---------------------------------------------------------------------------------------- the app
class Loop:
    def post(self, fn, *a):
        fn(*a)

    def after(self, ms, fn, *a):
        pass


class Net:
    """What PhoneHost and AlertsHost ask of the Network tab."""

    def __init__(self):
        self.state, self.lines, self.copied = {}, [], []
        self.mfr = None                                                 # no game picked (the Twitch page asks)
        self.ctx = types.SimpleNamespace(loop=Loop(), bus=types.SimpleNamespace(
            publish=lambda what, **k: self.copied.append(k)), store=types.SimpleNamespace(get=lambda *a: "en"))
        self.window = types.SimpleNamespace(service=lambda name: None)

    def set(self, **k):
        self.state.update(k)

    def get(self, k, d=None):
        return self.state.get(k, d)

    def log(self, text, level="info"):
        self.lines.append(text)

    def toast(self, *a):
        pass

    def refresh_subs(self):
        pass

    def shown(self):
        return False


@pytest.fixture
def host(monkeypatch, tmp_path):
    from pinball_decryptor.webui import phone_host
    monkeypatch.setattr(phone_host.config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(phone_host.PhoneHost, "port", 0)
    monkeypatch.setattr(phone_host.PhoneHost, "bind", "127.0.0.1")
    monkeypatch.setattr(phone_host.PhoneHost, "_look", lambda self, what: None)
    monkeypatch.setattr(phone_host.PhoneHost, "refresh", lambda self: None)
    sent = []
    monkeypatch.setattr(PA, "post", lambda topic, notice: sent.append((topic, notice)))
    monkeypatch.setenv("PAD_NO_NOTICES", "")
    h = phone_host.PhoneHost(Net())
    h.sent = sent
    yield h
    h.alerts.sender.close()
    h.close()


def ask(h, path, doc=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (h.server.port, path),
                                 json.dumps(doc).encode() if doc else None, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def test_only_the_alerts_on_opens_the_scores_and_nothing_of_the_page(host):
    assert host.server is None and not host.serving()
    assert host.alerts.do("turn", True)
    assert host.server is not None and not host.kept["on"]
    assert ask(host, "/champions?game=Jaws+1.02&scores=table") == (200, champion_photos.NOTHING)
    assert host.photos.listing("nothing kept") == champion_photos.NOTHING
    for path in ("/p", "/p/state", "/p/phone.js", "/champions/abc/1360x768.padgfx", "/night", "/"):
        assert ask(host, path)[0] in (403, 404), path
    host.alerts.do("turn", False)
    assert host.server is None


def test_a_posted_game_becomes_a_notice_and_the_file_keeps_it(host):
    a = host.alerts
    a.do("turn", True)
    a.do("names", "DAV, David")
    now = [0.0]
    a.watcher._clock = lambda: now[0]
    done = threading.Event()
    a.sender._said = lambda ok, why, notice: done.set()
    for number, who, score in ((1, "DAV", 1000), (2, "ABC", 2000)):
        base = {"source": "PAD score feed", "v": 1, "game": JAWS, "game_number": number}
        assert ask(host, "/scores", dict(base, game_type="standard", scores=[score]))[0] == 204
        assert ask(host, "/scores", dict(base, event="high_score", player=1, initials=who, score=score))[0] == 204
        a.watcher.high = number == 2
        now[0] += 10
        a.ticked()
    assert done.wait(10)
    assert host.sent == [(a.kept["topic"], {"title": "Your score on Jaws Premium/LE was beaten", "tag": "crossed_swords",
                                            "text": "ABC got 2,000. Your best is 1,000."})]
    a.tick()
    kept = alerts_host._load()
    assert kept["on"] and kept["topic"] == a.kept["topic"] and kept["mine"] == ["DAV", "David"]
    assert kept["bests"]["jaws"] == {"best": 1000, "top": 2000, "beaten": True, "tells": True}
    assert phone_page and a.kept["topic"] not in " ".join(host.net.lines)


def test_the_machine_check_tells_once_and_never_stops_the_pass(host, monkeypatch):
    from pinball_decryptor.core import machine_check
    a = host.alerts
    ev = types.SimpleNamespace(games=[1], crashes=[], health=[])
    seen = []
    monkeypatch.setattr(machine_check, "evidence_from_machine", lambda m, mid, names: seen.append(mid) or ev)
    monkeypatch.setattr(machine_check, "run", lambda ev: {"findings": [finding("Node 8 is gone", 3)]})
    told = []
    monkeypatch.setattr(a, "_tell", told.append)
    rec = {"id": "m1", "game": "jaws_le"}
    a.look_at(None, rec, {"new": ["x"]})
    assert seen == []                                       # the alerts are off
    a.do("turn", True)
    a.look_at(None, rec, {"new": []})                       # the first look, new games or not
    a.look_at(None, rec, {"new": []})
    assert seen == ["m1"]
    a.look_at(None, rec, {"new": ["x"]})
    assert len(seen) == 2 and len(told) == 1 and told[0]["text"].startswith("Node 8 is gone.")
    a.seen("m2", [finding("Node 8 is gone", 3)])            # the owner has it on the screen
    a.look_at(None, {"id": "m2", "game": "jaws_le"}, {"new": ["x"]})
    assert len(told) == 1

    def bad(*a):
        raise OSError("gone")
    monkeypatch.setattr(machine_check, "evidence_from_machine", bad)
    a.look_at(None, rec, {"new": ["x"]})
    a.do("kind", "health", False)
    monkeypatch.setattr(machine_check, "evidence_from_machine", lambda *a: pytest.fail("health alerts are off"))
    a.look_at(None, rec, {"new": ["x"]})


def test_recorded_games_with_a_dead_switch_make_one_notice(host, monkeypatch, tmp_path):
    """The whole way, with the real machine check over real recording files; the machine itself does not answer."""
    from pinball_decryptor.core import machine_history, machine_screen
    from tests.test_machine_check import game
    monkeypatch.setattr(machine_history, "root", lambda: str(tmp_path / "history"))

    def gone(*a, **kw):
        raise OSError("the machine is off")
    machine = types.SimpleNamespace(sh=gone)
    monkeypatch.setattr(machine_screen, "_bytes_of", lambda *a: b"")
    folder = tmp_path / "history" / "m1"
    folder.mkdir(parents=True)

    def played(games):
        for name, blob in games:
            (folder / name).write_bytes(blob)
    told = []
    a = host.alerts
    monkeypatch.setattr(a, "_tell", told.append)
    a.do("turn", True)
    rec = {"id": "m1", "game": "godzilla_le"}
    played(game(i) for i in range(5))
    a.look_at(machine, rec, {"new": ["x"]})
    assert told == []                                       # a healthy machine says nothing
    played(game(5 + i, skip=[(2, 4)]) for i in range(3))
    a.look_at(machine, rec, {"new": ["x"]})
    assert len(told) == 1 and told[0]["title"].startswith("Godzilla") and "stopped working" in told[0]["text"]
    played([game(8, skip=[(2, 4)])])
    a.look_at(machine, rec, {"new": ["x"]})
    assert len(told) == 1                                   # the same problem is not told twice


def test_a_new_name_only_after_yes(host, monkeypatch):
    a = host.alerts
    a.do("turn", True)
    first = a.kept["topic"]
    for yes in (False, True):
        monkeypatch.setattr(alerts_host.compat.messagebox, "askyesno", lambda *x, **k: yes)
        a.do("new_topic")
        assert (a.kept["topic"] != first) is yes
    a.do("copy")
    assert host.net.copied == [{"text": a.kept["topic"]}]
    assert host.net.state["alerts"]["code"] and not a.do("nonsense")
