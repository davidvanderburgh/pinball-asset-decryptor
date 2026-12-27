"""PAD-2555: Twitch chat votes. The lines of a chat read, a vote counted, when votes run and what the machine is told, the
optional sign-in, and the settings. Nothing here reaches Twitch: the chat and the sign-in are servers on this computer."""

import http.server
import json
import logging
import random
import socket
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request

import pytest

from pinball_decryptor.core import phone_page, twitch_account as TA, twitch_votes as TV
from pinball_decryptor.webui import twitch_host

GAME = "Godzilla Premium/LE 1.17"
CAN = [["mode 0", "Kaiju Rush"], ["mode 1", "Storm Surge"], ["stock wizard 1", "Monster Zero"], ["award points", ""],
       ["award extra", ""], ["handicap lights", ""]]
HERE = "192.168.1.50"


# ------------------------------------------------------------------------------------------------ reading a chat

def test_a_line_of_chat_is_read():
    line = ("@badge-info=;display-name=Some\\sOne;user-id=12345;user-type= :some_one!some_one@some_one.tmi.twitch.tv "
            "PRIVMSG #a_channel :2 : really")
    tags, nick, command, params = TV.parse(line)
    assert tags["user-id"] == "12345" and nick == "some_one" and command == "PRIVMSG"
    assert params == ["#a_channel", "2 : really"]
    assert TV.parse("PING :tmi.twitch.tv")[2:] == ("PING", ["tmi.twitch.tv"])
    for odd in ("", "@", ":", "@a=b", ":x", "   "):
        TV.parse(odd)                                       # never raises


@pytest.mark.parametrize("text, choice", [("1", 1), (" 2 ", 2), ("!vote 3", 3), ("!2", 2), ("vote2", 2), ("Vote 4!", 4), ("1.", 1),
                                          ("12", None), ("0", None), ("2 balls?", None), ("i vote 2", None), ("", None)])
def test_what_counts_as_a_vote(text, choice):
    assert (TV.vote_in(text) or None) == choice


@pytest.mark.parametrize("text, name", [("MyChannel", "mychannel"), ("@My_Channel ", "my_channel"),
                                        ("https://www.twitch.tv/mychannel?sr=a", "mychannel"), ("twitch.tv/abc/videos", "abc"),
                                        ("two words", ""), ("a\r\nJOIN #b", ""), ("", ""), (None, ""), ("ab", "")])
def test_a_channel_as_people_type_it(text, name):
    assert TV.channel_in(text) == name


def test_what_a_machine_offers_is_checked():
    got = TV.choices_in(CAN + [["mode 1; rm", "X"], ["award car", "CAR"], ["mode 5", "KAIJU-RUSH"], ["mode 6", ""], "x", [], [4, "x"]])
    assert got[0] == ("mode 0", "KAIJU RUSH") and ("award points", "10% MORE POINTS") in got
    assert [d for d, _n in got] == ["mode 0", "mode 1", "stock wizard 1", "award points", "award extra", "handicap lights"]
    assert TV.choices_in("nonsense") == TV.choices_in(None) == []
    assert len(TV.choices_in([["mode %d" % (i % 999), "M%d" % i] for i in range(500)])) <= TV.MOST_CAN


# ------------------------------------------------------------------------------------------------ one vote, and when

def test_one_vote_each_and_the_last_one_counts():
    b = TV.Ballot([("a", "A"), ("b", "B"), ("c", "C")])
    assert b.winner() is None
    for who, what in ((1, 1), (1, 1), (1, 2), (2, 2), (3, 3), (4, 9), (5, 0)):
        b.vote(who, what)
    assert b.counts() == [0, 2, 1] and b.winner() == 1


def test_a_tie_is_one_of_the_leaders_at_random():
    b = TV.Ballot([("a", "A"), ("b", "B"), ("c", "C")])
    b.vote(1, 1), b.vote(2, 3)
    assert {b.winner(random.Random(i)) for i in range(40)} == {0, 2}


class Table:
    """A machine and its votes, with a clock of its own."""

    def __init__(self, **settings):
        self.now, self.told = 1000.0, []
        self.kept = dict({"seconds": 30, "gap": 90, "choices": 3, "ticks": {}, "auto": True, "open": True}, **settings)
        self.r = TV.Rounds(lambda: self.kept, lambda what, **facts: self.told.append((what, facts)), lambda: self.now, random.Random(4))
        self.can = True

    def ask(self, who=HERE, **more):
        doc = dict({"game": GAME, "player": 1, "ball": 1, "in_play": True, "busy": False}, **more)
        if self.can:
            doc.setdefault("can", CAN)
            self.can = False
        return self.r.machine(who, doc)

    def wait(self, seconds, **more):
        for _ in range(int(seconds)):
            self.now += 1
            out = self.ask(**more)
        return out

    def opened(self):
        out = self.ask()
        for _ in range(400):
            if out["state"] == "open":
                return out
            out = self.wait(1)
        raise AssertionError("no vote opened")


def test_a_vote_from_its_start_to_the_mode_in_the_game():
    t = Table()
    assert t.ask()["state"] == "idle" and t.wait(14)["state"] == "idle"
    out = t.wait(1)
    assert out["state"] == "open" and out["left"] == 30 and len(out["opts"]) == 3 and "do" not in out
    names = [n for n, _v in out["opts"]]
    for who in range(3):
        assert t.r.vote(who, 2)
    t.r.vote(9, 1)
    out = t.wait(29)
    assert out["left"] == 1 and out["votes"] == 4 and out["opts"][1] == [names[1], 3]
    out = t.wait(1)
    assert out["state"] == "won" and out["win"] == 2 and out["left"] == 0
    do = out["do"]
    assert not t.r.vote(10, 1)                              # over
    assert t.wait(5)["do"] == do                            # said until the machine did it
    out = t.ask(done={"id": out["id"], "ok": True, "why": ""})
    assert out["state"] == "won" and "do" not in out
    assert t.wait(7)["state"] == "idle"
    assert [w for w, _f in t.told] == ["open", "won", "done"]
    assert t.r.view()["results"][0] == {"name": names[1], "votes": 3, "ok": True, "why": ""}
    assert t.wait(80)["state"] == "idle" and t.wait(12)["state"] == "open"


def test_a_player_with_no_score_is_not_asked_to_lose_some():
    t = Table()
    t.ask(can=[["award points", ""], ["handicap points", ""]])
    t.can = False
    assert t.wait(60, zero=1)["state"] == "idle"
    assert t.r.start_now() == "" and t.wait(5, zero=1)["state"] == "idle"
    out = t.wait(1)                                         # a score: the vote that waited opens
    assert out["state"] == "open" and len(out["opts"]) == 2


def test_the_machine_says_why_it_could_not():
    t = Table()
    out = t.opened()
    t.r.vote(1, 1)
    out = t.wait(30)
    t.ask(done={"id": out["id"] - 1, "ok": True})           # another vote's
    assert t.ask()["do"]
    t.ask(done={"id": out["id"], "ok": False, "why": "it could not start now"})
    assert t.r.view()["results"][0]["why"] == "it could not start now" and t.r.view()["results"][0]["ok"] is False


def test_a_machine_that_never_says_is_not_waited_for():
    t = Table()
    t.opened()
    t.r.vote(1, 1)
    assert t.wait(30 + 44)["state"] == "won" and t.wait(2)["state"] == "idle"


def test_nobody_votes_and_nothing_happens():
    t = Table()
    t.opened()
    out = t.wait(30)
    assert out["state"] == "none" and "do" not in out
    assert t.wait(7)["state"] == "idle" and t.told[-1][0] == "none"


def test_only_ticked_things_and_at_least_one_mode():
    t = Table(choices=2)
    for _ in range(12):
        names = [n for n, _v in t.opened()["opts"]]
        assert len(names) == 2 and not {"MONSTER ZERO", "EXTRA BALL"} & set(names)       # off until ticked
        assert {"KAIJU RUSH", "STORM SURGE"} & set(names)
        t.wait(60)
    t = Table(ticks={TV.key_of(do, name): do == "award extra" or do == "handicap lights" for do, name in TV.choices_in(CAN)})
    assert sorted(n for n, _v in t.opened()["opts"]) == ["EXTRA BALL", "LIGHTS OUT"]


def test_the_last_winner_is_not_offered_again_at_once():
    t = Table(choices=2)
    for _ in range(8):
        names = [n for n, _v in t.opened()["opts"]]
        t.r.vote(1, 1)
        out = t.wait(30)
        t.ask(done={"id": out["id"], "ok": True})
        assert names[0] not in [n for n, _v in t.opened()["opts"]]
        t.wait(40)


def test_no_vote_with_the_chat_away_or_one_choice_or_a_busy_machine():
    for t in (Table(open=False), Table(ticks={TV.key_of(d, n): False for d, n in TV.choices_in(CAN)[1:]})):
        t.ask()
        assert t.wait(200)["state"] == "idle"
    t = Table()
    t.ask()
    assert t.wait(40, busy=True)["state"] == "idle" and t.wait(1)["state"] == "open"


def test_the_button():
    t = Table(auto=False)
    assert t.r.start_now() == "game"
    t.ask()
    assert t.wait(200)["state"] == "idle"
    assert t.r.start_now() == "" and t.wait(1)["state"] == "open" and t.r.start_now() == "open"
    t = Table(ticks={TV.key_of(d, n): False for d, n in TV.choices_in(CAN)})
    t.ask()
    assert t.r.start_now() == "choices"


def test_a_game_that_ends_ends_its_vote():
    t = Table()
    t.opened()
    t.r.vote(1, 1)
    assert t.ask(in_play=False, over=1) == {"id": 0, "state": "idle"} and not t.r.playing()
    assert not t.r.vote(1, 1)
    assert t.ask()["state"] == "idle" and t.wait(14)["state"] == "idle"        # the next one starts afresh


def test_one_machine_at_a_time_and_a_silent_one_is_let_go():
    t = Table()
    t.opened()
    t.r.vote(1, 1)
    assert t.ask(who="192.168.1.51") == {"id": 0, "state": "idle"} and t.ask()["votes"] == 1
    t.now += 11
    assert t.r.tick() and not t.r.playing() and not t.r.tick()
    assert t.ask(who="192.168.1.51")["want"] == 1           # its own list is asked for


def test_the_list_is_asked_for_again():
    t = Table()
    t.can = False
    assert t.ask()["want"] == 1 and t.ask()["want"] == 1
    t.can = True
    assert "want" not in t.ask() and "want" not in t.ask()
    assert t.ask(game="Jaws Pro 1.02")["want"] == 1


@pytest.mark.parametrize("doc", [None, [], {}, {"game": 4}, "x"])
def test_a_post_that_is_no_machines(doc):
    assert Table().r.machine(HERE, doc) is None


# ------------------------------------------------------------------------------------------------ the chat reader

class TwitchChat(threading.Thread):
    """Twitch's chat server as far as a reader sees it."""

    def __init__(self, missing=False, refuse=()):
        super().__init__(daemon=True)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.at, self.got, self.there = self.sock.getsockname(), [], None
        self.missing, self.refuse, self.joined = missing, refuse, threading.Event()

    def run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        try:
            self.talk(c)
        except OSError:
            pass                    # the reader hung up

    def talk(self, c):
        for raw in c.makefile("rb"):
            line = raw.decode().rstrip("\r\n")
            self.got.append(line)
            if line.startswith("PASS ") and line[5:] in self.refuse:
                c.sendall(b":tmi.twitch.tv NOTICE * :Login authentication failed\r\n")
            elif line.startswith("JOIN #") and not self.missing:
                c.sendall(b":tmi.twitch.tv 001 x :Welcome, GLHF!\r\n@emote-only=0;room-id=1 :tmi.twitch.tv ROOMSTATE "
                          + line[5:].encode() + b"\r\n")
                self.there = c
                self.joined.set()

    def type(self, who, text):
        self.there.sendall(("@user-id=%s :v%s!v%s@v.tmi.twitch.tv PRIVMSG #chan :%s\r\n" % (who, who, who, text)).encode())


def until(what, seconds=8):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.02)


@pytest.fixture
def chats():
    made = []

    def make(server, **more):
        votes, states = [], []
        c = TV.Chat("chan", lambda who, n: votes.append((who, n)), states.append, server=server.at, tls=False, **more)
        c.FIRST_RETRY = 0.1
        made.append(c)
        c.start()
        return c, votes, states
    yield make
    for c in made:
        c.stop()
        c.join(5)
        assert not c.is_alive()


def test_votes_are_read_as_a_guest(chats):
    s = TwitchChat()
    s.start()
    c, votes, states = chats(s)
    until(lambda: "on" in states)
    s.type(1, "2"), s.type(2, "hello"), s.type(1, "!vote 3")
    s.there.sendall("@user-id=7 :z!z@z PRIVMSG #chan :1\r\nPING :tmi.twitch.tv\r\n".encode())
    until(lambda: len(votes) == 3 and "PONG :tmi.twitch.tv" in s.got)
    assert votes == [("1", 2), ("1", 3), ("7", 1)] and c.lines == 4
    assert any(line.startswith("NICK justinfan") for line in s.got)
    c.say("nothing is posted without a sign-in")
    time.sleep(0.1)
    assert not [line for line in s.got if line.startswith("PRIVMSG")]


def test_a_dropped_connection_comes_back(chats):
    s = TwitchChat()
    s.start()
    _c, votes, states = chats(s)
    until(lambda: "on" in states)
    s.there.sendall(b":tmi.twitch.tv RECONNECT\r\n")
    until(lambda: states.count("on") == 2)
    s.type(1, "2")
    until(lambda: votes == [("1", 2)])
    assert "lost" in states


def test_a_channel_that_is_not_there(chats, monkeypatch):
    monkeypatch.setattr(TV.Chat, "JOIN", 0.5)
    s = TwitchChat(missing=True)
    s.start()
    _c, _votes, states = chats(s)
    until(lambda: "missing" in states)


def test_posting_when_signed_in(chats):
    s = TwitchChat()
    s.start()
    c, _votes, states = chats(s, account=lambda: ("streamer", "secret-token"))
    until(lambda: c.posting)
    c.say("Vote now!\r\nPRIVMSG #other :x")
    until(lambda: any(line.startswith("PRIVMSG") for line in s.got))
    assert [line for line in s.got if line.startswith("PRIVMSG")] == ["PRIVMSG #chan :Vote now! PRIVMSG #other :x"]
    assert "PASS oauth:secret-token" in s.got and "NICK streamer" in s.got


def test_a_refused_sign_in_still_reads_votes(chats, caplog):
    caplog.set_level(logging.DEBUG)
    s = TwitchChat(refuse=("oauth:secret-token",))
    s.start()
    c, votes, states = chats(s, account=lambda: ("streamer", "secret-token"), on_refused=lambda: False)
    until(lambda: any(line.startswith("NICK justinfan") for line in s.got) and "on" in states)
    s.type(1, "2")
    until(lambda: votes == [("1", 2)])
    assert not c.posting and "secret-token" not in caplog.text


# ------------------------------------------------------------------------------------------------ the sign-in

class Service:
    """Twitch's sign-in: what it was asked, and the answers to give."""

    def __init__(self):
        outer = self
        self.asked, self.answers, self.valid = [], [], {"access-0000000001": "streamer"}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, doc):
                body = json.dumps(doc).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                login = outer.valid.get(self.headers.get("Authorization", "")[6:])
                outer.asked.append(("validate", {}))
                self.answer(200 if login else 401, {"login": login} if login else {"message": "invalid access token"})

            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                outer.asked.append((self.path.rsplit("/", 1)[1], form))
                self.answer(*outer.answers.pop(0))

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/oauth2" % self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def service():
    s = Service()
    yield s
    s.http.shutdown()
    s.http.server_close()


TOKENS = {"access_token": "access-0000000001", "refresh_token": "refresh-000000001"}
CODE = {"device_code": "dev", "user_code": "ABCD-1234", "verification_uri": "https://www.twitch.tv/activate?device-code=ABCD",
        "interval": 1, "expires_in": 600}


def test_signing_in_with_a_code(service):
    service.answers += [(200, CODE), (400, {"message": "authorization_pending"}), (200, TOKENS)]
    code = TA.ask_code("c" * 30, service.url)
    assert code["code"] == "ABCD-1234" and code["where"].startswith("https://www.twitch.tv/activate")
    code["every"] = 0.01
    tokens = TA.wait_for("c" * 30, code, threading.Event(), service.url)
    kept = []
    a = TA.Account("c" * 30, {}, kept.append, service.url)
    a.take(tokens)
    assert a.login == "streamer" and kept[-1] == {"access": "access-0000000001", "refresh": "refresh-000000001", "login": "streamer"}
    assert a.ready() == ("streamer", "access-0000000001") and "client_secret" not in str(service.asked)


@pytest.mark.parametrize("status, doc, why", [(400, {"message": "invalid client"}, TA.BAD_CLIENT), (200, {}, TA.ODD)])
def test_a_code_that_is_refused(service, status, doc, why):
    service.answers.append((status, doc))
    with pytest.raises(TA.SignInError, match=why[:30]):
        TA.ask_code("c" * 30, service.url)


def test_a_page_that_is_not_twitchs_is_never_opened(service):
    service.answers.append((200, dict(CODE, verification_uri="https://evil.example/x")))
    assert TA.ask_code("c" * 30, service.url)["where"] == TA.WHERE


def test_a_worn_out_token_is_renewed_and_kept_before_it_is_used(service):
    service.valid = {"access-0000000002": "streamer"}
    service.answers.append((200, {"access_token": "access-0000000002", "refresh_token": "refresh-000000002"}))
    kept = []
    a = TA.Account("c" * 30, {"access": "access-0000000001", "refresh": "refresh-000000001", "login": "streamer"}, kept.append,
                   service.url)
    assert a.ready() == ("streamer", "access-0000000002") and kept[0]["refresh"] == "refresh-000000002"
    assert [w for w, _f in service.asked] == ["validate", "token", "validate"]
    a.ready()
    assert len(service.asked) == 3                          # once an hour is enough


def test_a_sign_in_taken_back_is_forgotten(service):
    service.valid = {}
    service.answers.append((400, {"message": "Invalid refresh token"}))
    kept = []
    a = TA.Account("c" * 30, {"access": "access-0000000001", "refresh": "refresh-000000001", "login": "streamer"}, kept.append,
                   service.url)
    assert a.ready() is None and kept[-1] == {} and a.login == ""


def test_no_internet_keeps_the_sign_in():
    kept = []
    a = TA.Account("c" * 30, {"access": "a" * 12, "refresh": "r" * 12, "login": "streamer"}, kept.append, "http://127.0.0.1:9/oauth2")
    with pytest.raises(TA.NoAnswer):
        a.ready()
    assert not kept and a.login == "streamer"


# ------------------------------------------------------------------------------------------------ the page's side

class Loop:
    def post(self, f, *args):
        f(*args)

    def after(self, _ms, f, *args):
        f(*args)


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr(twitch_host.config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    chat = TwitchChat()
    chat.start()
    monkeypatch.setattr(twitch_host.TwitchHost, "server", chat.at)
    monkeypatch.setattr(twitch_host.TwitchHost, "tls", False)
    made = []

    def make():
        page, said = {}, []
        net = types.SimpleNamespace(ctx=types.SimpleNamespace(loop=Loop()), set=lambda **kw: page.update(kw),
                                    log=lambda text, *a: said.append(text))
        phone = types.SimpleNamespace(trouble=lambda: "", on_or_off=lambda: None, shown=lambda: None)
        h = twitch_host.TwitchHost(net, phone)
        h.page, h.said, h.server_chat = page, said, chat
        made.append(h)
        return h
    yield make
    for h in made:
        if h.chat:
            h.chat.stop()
            h.chat.join(5)


def test_from_the_channels_name_to_a_vote_on_the_page(host):
    h = host()
    assert not h.on
    assert not h.do("channel", "two words") and h.page["twitch"]["note"]
    h.do("channel", "https://twitch.tv/Chan")
    h.do("turn", True)
    until(lambda: h.chat_state == "on")
    doc = {"game": GAME, "player": 1, "ball": 1, "in_play": True, "busy": False}
    h.do("vote_now")
    assert "Start a game" in h.page["twitch"]["note"]
    h.asked(HERE, dict(doc, can=CAN))
    assert h.do("vote_now") and h.asked(HERE, doc)["state"] == "open"
    h.server_chat.type(5, "1")
    until(lambda: h.asked(HERE, doc)["votes"] == 1)
    h.tick()
    t = h.page["twitch"]
    assert t["channel"] == "chan" and t["vote"]["votes"] == 1 and t["game"] == TV.screen_name(GAME)
    offers = {o["name"]: o["on"] for o in t["offers"]}
    assert offers["KAIJU RUSH"] and offers["10% MORE POINTS"] and not offers["EXTRA BALL"] and not offers["MONSTER ZERO"]


def test_the_settings_are_kept_in_their_own_file(host, tmp_path):
    h = host()
    h.do("channel", "chan"), h.do("set", "seconds", "500"), h.do("set", "gap", 45), h.do("set", "choices", "x")
    h.do("tick", TV.key_of("award extra", "EXTRA BALL"), True)
    assert not h.do("set", "channel", "x") and not h.do("format", "c")
    assert (tmp_path / "twitch_votes.json").is_file() and not (tmp_path / "settings.json").exists()
    kept = host().kept
    assert (kept["channel"], kept["seconds"], kept["gap"], kept["choices"]) == ("chan", TV.SECONDS[1], 45, 3)
    assert kept["ticks"] == {TV.key_of("award extra", "EXTRA BALL"): True}


@pytest.mark.parametrize("text", ["", "[]", "{", '{"channel": 4, "ticks": [1], "games": {"X": 3}, "account": {"access": 1}, "gap": "a"}',
                                  pytest.param("[" * 100000, id="deep")])
def test_a_damaged_settings_file(host, tmp_path, text):
    (tmp_path / "twitch_votes.json").write_text(text)
    h = host()
    assert not h.on and h.kept["channel"] == "" and h.kept["gap"] == 90 and h.kept["account"] == {}


def test_signing_in_on_the_page(host, service, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(twitch_host.TwitchHost, "service", service.url)
    service.answers += [(200, CODE), (200, TOKENS)]
    h = host()
    assert not h.do("sign_in")                              # no client ID yet
    assert not h.do("client", "nope") and h.page["twitch"]["sign_why"]
    h.do("client", "c" * 30)
    h.do("sign_in")
    until(lambda: h.page["twitch"]["login"] == "streamer")
    assert "access-0000000001" not in json.dumps(h.page) + caplog.text + "".join(h.said)
    service.answers.append((200, {}))
    h.do("sign_out")
    until(lambda: any(w == "revoke" for w, _f in service.asked))
    assert not h.page["twitch"]["login"] and not host().kept["account"]


# ------------------------------------------------------------------------------------------------ the server's side

class Hub:
    def __init__(self, on=True):
        self.on, self.docs = on, []

    def __getattr__(self, name):
        return lambda *a, **k: None

    def key(self):
        return "k" * 25

    def chat_on(self):
        return self.on

    def chat_asked(self, address, doc):
        self.docs.append((address, doc))
        return {"id": 1, "state": "idle"} if isinstance(doc, dict) else None


def post(server, path, doc, **headers):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (server.port, path), json.dumps(doc).encode(),
                                 {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read()
            return r.status, json.loads(body) if body else None
    except urllib.error.HTTPError as e:
        return e.code, None


EVENT = {"source": "PAD score feed", "v": 1, "event": "score", "game": GAME, "game_number": 1, "player": 1, "ball": 1, "score": 10}


@pytest.fixture
def served():
    made = []

    def make(hub):
        s = phone_page.PhoneServer(hub, port=0, bind="127.0.0.1").start()
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def test_a_card_that_can_vote_is_told_and_an_older_one_is_not(served):
    s = served(Hub())
    assert post(s, "/scores", EVENT, **{phone_page.CHAT_HEADER: "1"})[1]["chat"] == 1
    assert "chat" not in (post(s, "/scores", EVENT)[1] or {})
    s = served(Hub(on=False))
    assert "chat" not in (post(s, "/scores", EVENT, **{phone_page.CHAT_HEADER: "1"})[1] or {})


def test_the_machine_asks_for_the_vote(served):
    hub = Hub()
    s = served(hub)
    assert post(s, "/chat", {"game": GAME}) == (200, {"id": 1, "state": "idle"}) and hub.docs == [("127.0.0.1", {"game": GAME})]
    assert post(s, "/chat", [1])[0] in (400, 413)
    hub.on = False
    assert post(s, "/chat", {"game": GAME}) == (200, {"id": 0, "state": "off"})


def test_only_stern_spike_2_and_3_offer_it():
    from types import SimpleNamespace
    from pinball_decryptor.core import registry
    registry.load_plugins()
    makers = {m.key: m for m in registry.all_manufacturers()}
    assert "stern" in makers and len(makers) > 5
    assert not [key for key, m in makers.items() if key != "stern" and TV.offered(m)]
    stern = makers["stern"]
    assert {era: TV.offered(SimpleNamespace(key="stern", _era=era, capabilities=stern.capabilities))
            for era in ("spike1", "spike2", "spike3")} == {"spike1": False, "spike2": True, "spike3": True}
