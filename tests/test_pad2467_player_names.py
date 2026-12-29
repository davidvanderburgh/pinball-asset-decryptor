"""PAD-2467: names typed on the phone page reach the machine in the answers to its score feed, are shown and spoken at
each turn, and go into the game's record, Play statistics and League night."""
import http.client
import io
import json
import time
import wave

import pytest

from pinball_decryptor.core import accessibility, league, phone_page as PP, player_names as PN
from pinball_decryptor.webui import phone_host as PH
from tests.test_pad2292_phone_page import LOCAL, Hub, _ask, _host, _on, _wait, app  # noqa: F401 - app is a fixture


def tone(seconds=0.5, rate=22050, ch=1, level=8000):
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(int(level if i // 40 % 2 else -level).to_bytes(2, "little", signed=True) * ch
                               for i in range(int(seconds * rate))))
    return f.getvalue()


def said(names):
    return {n: b"RIFF " + n.encode() for n in names}


def book(typed=(), speak=said):
    b = PN.Book(typed, speak=speak)
    _wait(lambda: not b._working)
    return b


# ------------------------------------------------------------------------------------------------ the names
def test_what_a_name_may_be():
    assert PN.clean(["  Ann \t B ", "x" * 40, 5, "\u202eevil\x00", "fifth"]) == ["Ann B", "x" * 24, "", "evil"]
    assert PN.clean(["", "Bob", "", ""]) == ["", "Bob"] and PN.clean([]) == []
    assert PN.clean_name("Zoe\u0308") == "Zoë"


def test_letters_the_machines_font_has():
    assert PN.shown("Zoë Łuk") == "Zoë Łuk" and PN.shown("Zoë Łuk", plain=True) == "Zoe Luk"
    assert PN.shown("Straße", plain=True) == "Strasse" and PN.shown("Ann 🎱") == "Ann" and PN.shown("日本") == ""


def test_a_set_of_names_has_one_number():
    assert PN.rev_of(["Ann"]) == PN.rev_of(["Ann"]) != PN.rev_of(["", "Ann"])
    assert 0 < PN.rev_of(["Ann"]) < 2 ** 31


def test_the_answer_waits_for_the_voice():
    go = []

    def slow(names):
        _wait(lambda: go)
        return said(names)
    b = PN.Book(speak=slow)
    names = b.type(["Ann", "", "Zoë"])
    got = b.answer(names, plain=True)
    assert got == {"rev": PN.rev_of(names), "names": names, "show": ["Ann", "", "Zoe"]} and b.said(names) is None
    go.append(1)
    _wait(lambda: b.said(names))
    got = b.answer(names)
    assert got["voice"] == "/names/voice/%d/" % got["rev"] and got["show"] == names
    assert b.wav(got["rev"], 3) == b"RIFF Zo\xc3\xab"
    assert b.wav(got["rev"], 2) == b.wav(got["rev"], 4) == b.wav(got["rev"], 0) == b.wav(1, 1) == b""


def test_no_voice_still_names():
    b = book(["Ann"], speak=lambda names: 1 / 0)
    assert b.said(["Ann"]) is False and "voice" not in b.answer(["Ann"])


def test_old_sets_are_let_go():
    b = book()
    for i in range(PN.MOST_SETS * 6):
        b.type(["n%d" % i])
        _wait(lambda: not b._working)
    assert len(b._sets) == PN.MOST_SETS and len(b._voices) <= PN.MOST_VOICES


def test_a_voice_is_mono_short_and_loud(tmp_path):
    p = tmp_path / "a.wav"
    p.write_bytes(tone(5, 44100, 2))
    with wave.open(io.BytesIO(PN.as_voice(str(p)))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, PN.RATE)
        assert w.getnframes() == int(PN.RATE * PN.MOST_SECONDS)
        assert 28000 < max(abs(int.from_bytes(w.readframes(1), "little", signed=True)) for _ in range(500)) <= 29000
    p.write_bytes(tone(level=0))
    assert PN.as_voice(str(p)) == b"" == PN.as_voice(str(tmp_path / "none.wav"))


def test_names_go_to_the_voice_by_file(monkeypatch, tmp_path):
    for kind in ("say", "espeak-ng", "sapi"):
        seen = []

        def run(cmd, **kw):
            seen.append((cmd, open(cmd[-1], encoding="utf-8").read()))
        monkeypatch.setattr(accessibility, "voice", lambda kind=kind: (kind, kind))
        monkeypatch.setattr(accessibility.subprocess, "run", run)
        accessibility.say_texts([("-o /etc/x\t\ny", str(tmp_path / "o.wav"))])
        cmd, text = seen[0]
        assert len(seen) == 1 and not any("etc" in c for c in cmd) and text.startswith("-o /etc/x y")
        assert text.count("\n") == 1


# ------------------------------------------------------------------------------------------------ the server
class NamesHub(Hub):
    def __init__(self):
        super().__init__()
        self.book, self.on = book(), True

    def phone_on(self):
        return self.on

    def names_for(self, address, game, plain=False, levels=False):
        return self.book.answer(self.book.typed, plain) if self.book.typed else None

    def type_names(self, names):
        return self.book.type(names)

    def voice(self, rev, player):
        return self.book.wav(rev, player)


@pytest.fixture
def served():
    hub = NamesHub()
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    yield hub, server
    server.close()


POST = {"source": "PAD score feed", "game": "Godzilla LE", "event": "ball_start", "game_number": 4, "players": 2,
        "player": 1, "ball": 1, "scores": [10, 20]}


def test_typing_names_needs_the_key(served):
    hub, server = served
    assert _ask(server, "POST", "/p/names", {"names": ["Ann"]}, key="")[0] == 403 and hub.book.typed == []
    for bad in ("Ann", [1], ["a"] * 5, None):
        assert _ask(server, "POST", "/p/names", {"names": bad})[0] == 400
    code, body = _ask(server, "POST", "/p/names", {"names": [" Ann ", "Bob", ""]})[:2]
    assert code == 200 and json.loads(body)["names"] == ["Ann", "Bob"] == hub.book.typed
    hub.on = False
    assert _ask(server, "POST", "/p/names", {"names": []})[0] == 404 and hub.book.typed == ["Ann", "Bob"]


def test_only_a_machine_that_asks_is_told(served):
    hub, server = served
    assert _ask(server, "POST", "/scores", POST, key="", X_PAD_Names="1")[0] == 204
    hub.book.type(["Zoë"])
    _wait(lambda: hub.book.said(["Zoë"]))
    assert _ask(server, "POST", "/scores", POST, key="")[0] == 204
    assert server.board.view()["names"] == ["Zoë"]
    code, body = _ask(server, "POST", "/scores", POST, key="", X_PAD_Names="plain")[:2]
    got = json.loads(body)
    assert code == 200 and got["names"] == ["Zoë"] and got["show"] == ["Zoe"]
    # a voice needs no key: a machine has none
    assert _ask(server, "GET", got["voice"] + "1", key="")[:2] == (200, b"RIFF Zo\xc3\xab")
    for bad in ("2", "0", "5", "", "1/x"):
        assert _ask(server, "GET", got["voice"] + bad, key="")[0] == 404
    assert _ask(server, "GET", "/names/voice/12345/1", key="")[0] == 404


def test_the_answer_is_small_and_plain(served):
    """What the machines' little readers rely on: no \\u, one line, under 1 KB."""
    hub, server = served
    hub.book.type(['"\\' * 12, "ÿ" * 24, "日" * 24, "Ž" * 24])
    body = _ask(server, "POST", "/scores", POST, key="", X_PAD_Names="1")[1]
    assert len(body) < 1000 and b"\\u" not in body and b"\n" not in body


def test_the_board_keeps_the_names_of_the_last_game():
    b = PP.ScoreBoard()
    b.take("a", dict(POST, names=["Cy", "Di"]), ["Ann"], True)
    assert b.view()["names"] == ["Cy", "Di"] and b.view()["takes"]
    b.take("a", dict(POST, event=None, names=["Cy", "Di"]) | {"event": None})
    assert b.view()["names"] == ["Cy", "Di"] and not b.view()["playing"]


# ------------------------------------------------------------------------------------------------ in the app
@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(PN.Book.__init__, "__defaults__", ((), said))


def test_names_are_kept_and_shown_on_the_phone(app, quiet, tmp_path):  # noqa: F811
    with app.open(mfr="stern") as w:
        _on(w)
        host = _host(w)
        assert host.state()["names"] == {"names": [], "note": PH.NOT_HEARD}
        assert json.loads(_ask(host.server, "POST", "/p/names", {"names": ["Ann", "Bob"]}, key=host.key())[1])["ok"]
        _wait(lambda: json.loads((tmp_path / "cfg" / "phone_page.json").read_text()).get("names") == ["Ann", "Bob"])
        _ask(host.server, "POST", "/scores", POST, key="")
        state = host.state()
        assert state["names"]["note"] == PH.NOT_TAKEN and state["scores"]["names"] == ["Ann", "Bob"]
        assert "source" not in state["scores"]
        assert _ask(host.server, "POST", "/scores", POST, key="", X_PAD_Names="1")[0] == 200
        assert host.state()["names"] == {"names": ["Ann", "Bob"], "note": ""}
    with app.open(mfr="stern") as w:
        assert _host(w).book.typed == ["Ann", "Bob"]


def test_a_league_match_fills_the_names(app, quiet):  # noqa: F811
    with app.open(mfr="stern") as w:
        _on(w)
        host = _host(w)

        def post(doc):
            return _ask(host.server, "POST", "/scores", doc, key="", X_PAD_Names="1")
        host.type_names(["Eve"])
        _wait(lambda: w.state("network")["league"].get("phone_names") == ["Eve"])
        assert w.call("network.league_do", "phone_names") and not w.call("network.league_do", "phone_names")
        w.call("network.league_do", "add_players", ["Ann"])
        w.call("network.league_do", "add_machine", "Godzilla")
        w.call("network.league_do", "start")
        post(POST)
        _wait(lambda: host.league.match_ids())
        got = json.loads(post(POST)[1])["names"]
        assert sorted(got) == ["Ann", "Eve"] and host.state()["names"]["note"] == PH.LEAGUE_NAMES
        # typed on the phone since: those, until the next match
        host.type_names(got[::-1])
        assert json.loads(post(POST)[1])["names"] == got[::-1]
        post({"source": "PAD score feed", "game": "Godzilla LE", "game_number": 4, "time": 5, "scores": [111, 222],
              "names": got[::-1]})
        filled = _wait(lambda: [m for m in host.league.night.matches() if m["scores"]])[0]
        by = {host.league.night.player(p)["name"]: s for p, s in zip(filled["players"], filled["scores"])}
        assert by == {got[1]: 111, got[0]: 222}
        _wait(lambda: host.league.match_ids() and not host.league.match_ids() & host._over)
        assert host._players("127.0.0.1", "Godzilla LE")[1] is True


def test_other_names_change_nothing_in_a_match():
    n = league.Night()
    n.add_players(["Ann", "Bob"])
    n.add_machine("Godzilla", "a", "Godzilla LE")
    n.start()
    match = n.matches()[0]
    ours = [n.player(p)["name"] for p in match["players"]]
    for names in (None, "x", [], ["Ann", "Cy"], ["Ann", "Ann"], [3, None], ["", ""]):
        assert n._in_order(match, [1, 2], names) == [1, 2]
    assert n._in_order(match, [1, 2], ours) == [1, 2] and n._in_order(match, [1, 2], [ours[1].upper(), ours[0]]) == [2, 1]
    assert n.up() == {("a", "godzillale"): (match["id"], ours)}
