"""PAD-2718: trophies. The rules and who earns one (core/trophies.py), from the posts and from the recordings; the routes
(core/phone_page.py); the app's side (webui/trophies_host.py)."""

import datetime
import json
import os

import pytest

from pinball_decryptor.core import flight_record as F, phone_page as PP, play_stats as P, trophies as T
from pinball_decryptor.webui import trophies_host
from tests.test_pad2292_phone_page import LOCAL, Hub, _ask, _wait
from tests.test_pad2608_live_pages import host  # noqa: F401 - a fixture
from tests.test_play_stats import ENTER, MADE, START, game as rec_game, head, hit, rec, store as recordings, text, who as rec_who  # noqa: F401

M = "192.168.1.31"
GAME = "Godzilla Premium/LE 1.17"
DAY = 86400
T0 = datetime.datetime(2026, 12, 30, 12).timestamp()


def report(scores, names=("Ann", "Bob"), number=1, **more):
    return dict({"source": "PAD score feed", "game": GAME, "game_number": number, "game_type": "standard",
                 "players": len(scores), "scores": scores, "names": list(names)}, **more)


def result(player, won=True, points=0, mode="Hedorah", names=("Ann", "Bob"), event="mode_result", **more):
    doc = dict({"source": "PAD score feed", "event": event, "game": GAME, "player": player, "mode": mode, "kind": "card",
                "names": list(names)}, **more)
    return dict(doc, won=won, points=points) if event == "mode_result" else doc


class Shelf:
    """Trophies with a clock and a Players list of their own."""

    def __init__(self, folder):
        self.folder, self.now, self.people = str(folder), T0, []
        self.open()

    def open(self):
        self.t = T.Trophies(os.path.join(self.folder, "trophies.json"), os.path.join(self.folder, "trophies"),
                            lambda: self.people, lambda: self.now)

    def make(self, kind="score", first=False, game="", **rule):
        one, why = self.t.put("", "A trophy", dict(rule, kind=kind), game, first)
        assert one and not why
        self.now += 60
        return one

    def play(self, *docs, wait=600, names=()):
        """The names given for each post in turn."""
        out = []
        for doc in docs:
            out.append([a["name"] for a in self.t.heard(M, doc, names)])
            self.now += wait
        return out[0] if len(out) == 1 else out


@pytest.fixture
def shelf(tmp_path):
    return Shelf(tmp_path)


def recorded(scores=(5, 9), names=("Ann", "Bob"), end=T0 + 660, type="standard", modes=(), title="Godzilla LE"):
    return {"title": title, "start": end - 600, "end": end, "names": list(names), "scores": list(scores), "type": type,
            "modes": [list(m) for m in modes]}


# ------------------------------------------------------------------------------------------------ the rules
def test_a_score_goes_to_the_player_who_made_it_once(shelf):
    shelf.make(points=1000)
    assert shelf.play(report([400, 999])) == []
    assert shelf.play(report([400, 1000], number=2)) == ["Bob"]
    assert shelf.play(report([400, 1000], number=2), wait=5) == []              # the same post again
    assert shelf.play(report([400, 7000], number=3)) == []                      # once a player, for good
    assert shelf.play(report([1000, 0], number=4)) == ["Ann"]
    assert [(a["name"], a["score"], a["game"]) for a in shelf.t.view()[0]["has"]] == [("Bob", "1000", "Godzilla"),
                                                                                       ("Ann", "1000", "Godzilla")]


@pytest.mark.parametrize("more", [{"challenge": "one_ball"}, {"game_type": "coop"}, {"game_type": "team"}, {"names": []},
                                  {"names": ["", ""]}])
def test_games_that_earn_no_score_trophy(shelf, more):
    shelf.make(points=10)
    assert shelf.play(dict(report([400, 900]), **more)) == []


def test_names_typed_on_the_phone_stand_in_for_a_post_without(shelf):
    shelf.make(points=500)
    doc = report([400, 900])
    del doc["names"]
    assert shelf.play(doc, names=("Ann", "Bob")) == ["Bob"]


def test_a_mode_won_and_not_one_that_ran_out(shelf):
    shelf.make("mode", mode="hedorah")
    assert shelf.play(result(1, won=False), result(1, event="mode_end"), result(2, mode="Biollante"), result(2)) == [[], [], [], ["Bob"]]
    assert shelf.play(result(2, points=5)) == []


def test_a_mode_played_to_its_end_also_where_the_feed_only_says_it_ended(shelf):
    shelf.make("mode", mode="Hedorah", won=False)
    assert shelf.play(result(1, won=False), wait=1) == ["Ann"]
    assert shelf.play(result(2, event="mode_end"), wait=60) == []               # the same end again, with the next player up
    assert shelf.play(result(2, event="mode_end")) == ["Bob"]                   # the game's own mode: the plain end is all there is


def test_a_win_like_an_earlier_one_still_counts(shelf):
    other = shelf.make(points=10 ** 9)
    assert shelf.play(result(2)) == []                                          # kept: a trophy exists
    shelf.make("mode", mode="Hedorah")
    assert shelf.play(result(2)) == ["Bob"]
    assert shelf.t.remove(other)


def test_two_modes_that_end_together(shelf):
    """PAD-2750: both results go out first, then both plain ends."""
    shelf.make("mode", mode="Hedorah", won=False), shelf.make("mode", mode="Biollante", won=False)
    assert shelf.play(result(1, won=False), result(1, mode="Biollante", won=False), result(2, event="mode_end"),
                      result(2, mode="Biollante", event="mode_end"), wait=1) == [["Ann"], ["Ann"], [], []]


def test_a_run_whose_player_has_a_name_only_on_the_report(shelf):
    """PAD-2750: Spike 1 and every machine that asks for initials after the game."""
    shelf.make("mode", mode="Hedorah")
    none = dict(names=(), game_number=1)
    assert shelf.play(result(2, **none), report([5, 9])) == [[], ["Bob"]]
    assert shelf.play(result(1, names=(), game_number=3), report([5, 9], number=4)) == [[], []]              # another game's report
    assert shelf.play(result(1, names=(), game_number=5), result(1, event="game_start", names=()), report([5, 9], number=5)) == [[], [], []]


def test_a_run_told_after_its_games_report(shelf):
    """PAD-2750: Spike 1 sends the report first, whatever still waits."""
    shelf.make("mode", mode="Hedorah")
    assert shelf.play(report([5, 9]), result(2, names=(), game_number=2), result(1, names=(), game_number=1)) == [[], [], ["Ann"]]


def test_a_modes_board(shelf):
    want, beat = shelf.make("board", mode="Hedorah", points=5000), shelf.make("board", mode="Hedorah")
    assert shelf.play(result(1, points=4000)) == []                             # the first run has nothing to beat
    assert shelf.play(result(2, points=4000, won=False)) == []
    assert shelf.play(result(2, points=4001)) == ["Bob"]
    assert shelf.play(result(1, points=9000)) == ["Ann", "Ann"]
    assert [[a["name"] for a in t["has"]] for t in shelf.t.view() if t["id"] in (want, beat)] == [["Ann"], ["Bob", "Ann"]]


def test_the_best_run_outlives_the_list_of_runs(shelf, monkeypatch):
    monkeypatch.setattr(T, "MOST_RUNS", 2)
    shelf.make("board", mode="Hedorah")
    shelf.play(result(1, points=9000), *[result(2, points=n) for n in (3, 2, 1)])
    shelf.open()
    assert shelf.play(result(2, points=8000)) == [] and shelf.play(result(2, points=9001)) == ["Bob"]


def test_wins_in_a_row(shelf):
    shelf.make("streak", of="wins", count=2)
    assert shelf.play(report([1, 2]), report([900], names=["Bob"], number=2), report([5, 4], number=3), report([6, 6], number=4),
                      report([7, 6], number=5), report([8, 6], number=6)) == [[], [], [], [], [], ["Ann"]]


def test_days_in_a_row(shelf):
    shelf.make("streak", of="days", count=3)
    assert shelf.play(report([1, 2]), report([1, 3], number=2)) == [[], []]
    shelf.now = T0 + DAY
    assert shelf.play(report([4], names=["Bob"])) == []
    shelf.now = T0 + 2 * DAY
    assert shelf.play(report([5, 6], challenge="x")) == ["Bob"]                 # a day is a day, whatever was played


def test_scores_in_a_row_with_a_recorded_game_between(shelf):
    """The recorded game is read last and was played second: the streak is judged in the order of play."""
    shelf.make("streak", of="score", count=3, points=100)
    first = shelf.now
    assert shelf.play(report([100], names=["Ann"]), report([300], names=["Ann"], number=3)) == [[], []]
    assert [a["name"] for a in shelf.t.recorded([recorded([200], ["Ann"], first + 300)])] == ["Ann"]


def test_first_to_do_it(shelf):
    shelf.make(points=100, first=True)
    assert shelf.play(report([200, 300])) == ["Bob"]                            # of one game, the better score
    assert shelf.play(report([900, 1], number=2)) == []


def test_one_games_trophy_whatever_its_version_or_model(shelf):
    shelf.make(points=100, game="Godzilla LE 1.15")
    assert shelf.play(dict(report([200, 1]), game="Jaws LE 1.02")) == []
    assert shelf.play(report([200, 1])) == ["Ann"]
    assert T.game_key("The Mandalorian Pro 1.4") == T.game_key("Mandalorian LE") == "mandalorian"
    assert T.game_name("Godzilla Premium/LE 1.17") == "Godzilla"


# ------------------------------------------------------------------------------------------------ never twice
def test_posted_recorded_and_after_a_restart_is_one_game(shelf):
    shelf.make(points=5), shelf.make("mode", mode="Hedorah")
    assert shelf.play(result(2, points=7), report([1, 9])) == [["Bob"], ["Bob"]]
    shelf.open()
    # initials in the recording: the names typed for the posted game are the players
    g = recorded([1, 9], ["ANN", "BBB"], shelf.now - 500, modes=[(2, True, 7, "Hedorah")])
    assert shelf.t.recorded([g]) == [] and shelf.t.recorded([g]) == []
    shelf.open()
    assert shelf.t.recorded([g]) == [] and len(shelf.t._games) == len(shelf.t._runs) == 1


def test_a_recording_alone_earns_both_once(shelf):
    shelf.make(points=5), shelf.make("mode", mode="Hedorah")
    g = recorded([1, 9], modes=[(1, False, 3, "Hedorah"), (2, True, 7, "Hedorah"), (2, True, 7, "Hedorah")])
    assert [a["name"] for a in shelf.t.recorded([g])] == ["Bob", "Bob"]
    assert shelf.t.recorded([g]) == [] and len(shelf.t._runs) == 3
    coop = recorded([50, 90], ["Cy", "Di"], type="coop")
    assert shelf.t.recorded([coop]) == []


def test_a_machine_that_started_again_counts_from_one(shelf):
    shelf.make(points=1000)
    assert shelf.play(report([1, 2]), report([1, 1000])) == [[], ["Bob"]]       # both its game 1


def test_only_what_was_played_since_the_trophy_was_made(shelf):
    shelf.make(points=10 ** 9)
    shelf.play(report([1, 900]))
    shelf.make(points=500)
    assert shelf.t.view()[1]["has"] == [] and shelf.t.recorded([recorded([1, 901], end=T0 - 50)]) == []


def test_a_renamed_player_keeps_it(shelf):
    shelf.people = [{"id": "p1", "name": "Bob", "aka": []}]
    shelf.make(points=5)
    assert shelf.play(report([1, 9])) == ["Bob"]
    shelf.people = [{"id": "p1", "name": "Robert", "aka": ["Bob"]}]
    assert shelf.play(report([1, 10], names=["Ann", "Robert"], number=2)) == []
    assert [a["name"] for a in shelf.t.view()[0]["has"]] == ["Robert"]
    shelf.people = []                                                           # taken off the list
    assert shelf.play(report([1, 11], names=["Ann", "Robert"], number=3)) == []


def test_a_player_added_to_the_list_after_it_was_earned(shelf):
    shelf.make(points=5)
    assert shelf.play(report([1, 9])) == ["Bob"]
    shelf.people = [{"id": "p1", "name": "Bob", "aka": []}]
    assert shelf.play(report([1, 10], number=2)) == []


def test_taken_back_it_can_be_earned_again_by_a_later_game_only(shelf):
    shelf.make(points=5)
    doc = report([1, 9])
    shelf.play(doc)
    assert shelf.t.take_back(shelf.t.view()[0]["has"][0]["id"]) and not shelf.t.take_back("0" * 12)
    shelf.now += 5
    assert shelf.play(doc) == [] and shelf.t.view()[0]["has"] == []
    assert shelf.play(report([1, 10], number=2)) == ["Bob"]


# ------------------------------------------------------------------------------------------------ the file
def test_kept_and_read_again(shelf):
    one = shelf.make(points=5, first=True, game="Godzilla LE")
    shelf.play(report([1, 9]))
    was = shelf.t.view()
    shelf.open()
    assert shelf.t.view() == was
    assert T.said(was[0]) == "Score 5 or more in one game. Only on Godzilla. Only the first player to do it gets it."
    shelf.t.remove(one)
    shelf.open()
    assert not shelf.t.any() and shelf.t.latest() == []


@pytest.mark.parametrize("words", ["{", "[]", '{"trophies": 5}', "\xff"])
def test_a_file_that_cant_be_read_is_put_aside(shelf, words):
    with open(shelf.t.path, "w", encoding="latin-1") as f:
        f.write(words)
    shelf.open()
    assert not shelf.t.any() and os.path.exists(shelf.t.path + ".bad")


def test_odd_entries_in_the_file_are_left_out(shelf):
    shelf.make(points=5)
    doc = json.load(open(shelf.t.path, encoding="utf-8"))
    doc["trophies"] += [None, {"id": "../../x"}, dict(doc["trophies"][0], id="a" * 12, rule={"kind": "score", "points": -4}),
                        dict(doc["trophies"][0], id="b" * 12, picture="../../secret")]
    doc.update(awards=[{"trophy": "gone"}, 4], games="no", runs=[{"mode": 5}], bests=[1])
    json.dump(doc, open(shelf.t.path, "w", encoding="utf-8"))
    shelf.open()
    assert [(t["id"], t["picture"]) for t in shelf.t.view()][1:] == [("b" * 12, "")]
    assert shelf.play(report([1, 9])) == ["Bob", "Bob"]


@pytest.mark.parametrize("rule, why", [
    ({"kind": "score"}, T.NO_POINTS), ({"kind": "score", "points": True}, T.NO_POINTS), ({"kind": "mode", "mode": " "}, T.NO_MODE),
    ({"kind": "board"}, T.NO_MODE), ({"kind": "streak", "of": "wins", "count": 1}, T.NO_COUNT),
    ({"kind": "streak", "of": "score", "count": 3}, T.NO_POINTS), (None, T.NO_POINTS)])
def test_a_rule_that_says_too_little(shelf, rule, why):
    assert shelf.t.put("", "X", rule) == ("", why)
    assert shelf.t.put("", " ", {"kind": "score", "points": 5}) == ("", T.NO_NAME)


def test_pictures(shelf, tmp_path):
    from PIL import Image
    Image.new("RGB", (900, 300), "red").save(tmp_path / "wide.jpg")
    (tmp_path / "not.png").write_text("hello")
    one = shelf.make(points=5)
    with pytest.raises(ValueError):
        T.read_picture(str(tmp_path / "not.png"))
    assert shelf.t.set_picture(one, T.read_picture(str(tmp_path / "wide.jpg"))) == ""
    first = shelf.t.view()[0]["picture"]
    assert shelf.t.picture(first)[:4] == shelf.t.thumb(first)[:4] == b"\x89PNG" and shelf.t.picture("../trophies") == b""
    shelf.t.set_picture(one, None)
    assert shelf.t.picture(first) == b"" and os.listdir(shelf.t.folder) == []


# ------------------------------------------------------------------------------------------------ the recordings
def test_a_recording_says_how_a_mode_went_and_what_game_it_was(recordings):
    def res(ms, player, won, points, mode):
        return text(ms, "M", mode) + rec(ms, F.MARK, F.MARK_MODE_RESULT, player | (256 if won else 0), points & 0xffffffff, points >> 32)
    body = rec_who(1010, 1, F.PLAYER_NAME, "Ann") + rec_who(1011, 2, F.PLAYER_NAME, "Bob") + hit(MADE, 5000)
    body += res(9000, 2, True, 5_000_000_000, "Hedorah") + res(20000, 1, False, 7, "Hedorah")
    recordings(head() + rec_game(1000, body, hi=61000, scores=(5, 9)) + text(61001, "M", "coop")
               + rec(61001, F.MARK, F.MARK_GAME_TYPE, 0, 0, 61001))
    got = P.finished("id-test", START - 5)
    assert [(g["names"], g["scores"], g["type"], g["modes"]) for g in got] == [
        (["Ann", "Bob"], [5, 9], "coop", [[2, True, 5_000_000_000, "Hedorah"], [1, False, 7, "Hedorah"]])]
    assert P.finished("id-test", START + 90000) == []


# ------------------------------------------------------------------------------------------------ the server
class TrophyHub(Hub):
    def live_on(self):
        return True

    def trophies_list(self):
        return {"rev": 3, "players": [{"name": "Bob", "trophies": []}]}

    def trophy_picture(self, one):
        return b"\x89PNG" if one == "a" * 12 else b""


@pytest.fixture
def served():
    server = PP.PhoneServer(TrophyHub(), port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    yield server
    server.close()


def test_the_routes_and_who_may_ask(served):
    assert _ask(served, "GET", "/p/trophies", key=None)[0] == 403
    assert json.loads(_ask(served, "GET", "/p/trophies")[1])["players"][0]["name"] == "Bob"
    code, body, h = _ask(served, "GET", "/live/trophy/%s.png" % ("a" * 12), key=None)       # the TV has no key
    assert (code, body, h["Content-Type"]) == (200, b"\x89PNG", "image/png")
    for path in ("/live/trophy/%s.png" % ("b" * 12), "/live/trophy/..%2f..%2fx.png", "/live/trophy/"):
        assert _ask(served, "GET", path, key=None)[0] == 404


# ------------------------------------------------------------------------------------------------ the app
def _make(h, **rule):
    assert h.trophies.do("save", "", {"name": "Big", "rule": rule or {"kind": "score", "points": 500}}) == ""


def test_the_first_trophy_starts_the_server_and_a_post_shows_everywhere(host):  # noqa: F811
    h = host()
    h.trophies.publish()
    assert h.net.state["trophies"]["items"] == [] and not h.serving()
    _make(h)
    _make(h, kind="mode", mode="Hedorah")
    _wait(lambda: h.address())
    rev = h.trophies.rev
    assert _ask(h.server, "POST", "/scores", result(2, points=7), key=None)[0] == 204
    for _ in range(2):
        assert _ask(h.server, "POST", "/scores", report([400, 900]), key=None)[0] == 204
    _wait(lambda: h.trophies.rev > rev and sum(len(t["has"]) for t in h.net.state["trophies"]["items"]) == 2)
    assert [(p["name"], [t["title"] for t in p["trophies"]]) for p in h.trophies_list()["players"]] == [("Bob", ["Big", "Big"])]
    assert [(t["title"], t["who"], t["picture"]) for t in h.live_state([])["trophies"]] == [("Big", "Bob", "")] * 2
    assert h.net.lines.count("Bob earned the trophy Big.") == 2
    again = host()
    assert again.serving() and [t["who"] for t in again.trophies.shown()] == ["Bob", "Bob"]


def test_asking_before_what_was_earned_goes(host, monkeypatch):  # noqa: F811
    h = host()
    _make(h)
    _wait(lambda: h.address())
    _ask(h.server, "POST", "/scores", report([400, 900]), key=None)
    _wait(lambda: h.trophies.shown())
    one, asked = h.trophies.store.view()[0], []
    monkeypatch.setattr(trophies_host.compat.messagebox, "askyesno", lambda *a, **k: asked.append(a) or len(asked) > 1)
    assert not h.trophies.do("remove", one["id"]) and h.trophies.on
    assert h.trophies.do("take_back", one["has"][0]["id"]) and not h.trophies.shown()
    assert h.trophies.do("remove", one["id"]) and len(asked) == 2 and not h.serving()   # nobody has it: nothing to ask
    assert not h.trophies.do("nothing") and h.trophies.do("save", "", None) == T.NO_NAME


def test_a_picture_that_is_none_says_so_on_its_row(host, monkeypatch, tmp_path):  # noqa: F811
    h = host()
    _make(h)
    one = h.trophies.store.view()[0]["id"]
    (tmp_path / "x.png").write_text("no")
    monkeypatch.setattr(trophies_host.compat.filedialog, "askopenfilename", lambda **k: str(tmp_path / "x.png"))
    assert h.trophies.do("picture", one)
    _wait(lambda: h.net.state["trophies"]["items"][0]["why"] == T.NOT_A_PICTURE)
    assert not h.net.state["trophies"]["items"][0]["busy"]


def test_the_pages_say_every_rule():
    words = [T.words_of({"rule": T.clean_rule(r)[0]}) for r in (
        {"kind": "score", "points": 5}, {"kind": "mode", "mode": "x"}, {"kind": "mode", "mode": "x", "won": False},
        {"kind": "board", "mode": "x"}, {"kind": "board", "mode": "x", "points": 3}, {"kind": "streak", "of": "wins", "count": 2},
        {"kind": "streak", "of": "days", "count": 2}, {"kind": "streak", "of": "score", "count": 2, "points": 9})]
    assert {w for w, _v in words} == set(T.RULE_TEXT[:-2])
    for text_, values in words:
        assert "{" not in text_.format(**values)
