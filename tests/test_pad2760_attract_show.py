"""PAD-2760: the TV page's attract show between games: when it runs, its pages and where their dots are
(static/js/core/attractshow.js), and the champions' photos the server gives it."""

import io
import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.core import champion_photos as CP, phone_page as PP
from tests.test_pad2608_live_pages import LOCAL, LiveHub, _ask

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
CORE = os.path.join(PP.LIVE, "..", "js", "core")


# ------------------------------------------------------------------------------------------------ the page's side
@pytest.fixture(scope="module")
def js(tmp_path_factory):
    at = tmp_path_factory.mktemp("attract")
    names = ("attractshow", "moments", "trophymoment", "dots")
    for name in names:
        with open(os.path.join(CORE, name + ".js"), encoding="utf-8") as f:
            text = f.read()
        for other in names:
            text = text.replace("./%s.js" % other, "./%s.mjs" % other)
        (at / (name + ".mjs")).write_text(text, encoding="utf-8")
    (at / "help.mjs").write_text("""
export const words = { start: "Press Start", champion: "Grand champion", today: "Today's best", trophy: "Latest trophies", player: (n) => "Player " + n,
  digits: (s) => BigInt(s).toLocaleString("en") };
export const champ = (i, more) => ({ id: "c" + i, key: "k" + i, game: "Game " + i, who: "KAT", player: 1, score: "1000", photo: "", ...more });
export const day = (i) => ({ key: "k" + i, game: "Game " + i, top: [1, 2, 3, 4].map((n) => ({ id: `t${i}.${n}`, who: n === 2 ? "" : "Kat", player: n, score: "5000" })) });
export const cup = (i) => ({ id: "x" + i, title: "Tamer " + i, who: "Kat", game: "Game 1", picture: "" });
export const box = (i, more) => ({ id: "m" + i, game: "Game " + i, playing: false, last: ["5000"], ...more });
export const state = (more) => ({ champions: [], today: [], trophies: [], machines: [], duels: [], ...more });
export const many = (n, make) => Array.from({ length: n }, (_, i) => make(i + 1));
""", encoding="utf-8")

    def run(code):
        (at / "t.mjs").write_text('import * as A from "./attractshow.mjs";\nimport { words, champ, day, cup, box, state, many } from "./help.mjs";\n'
                                  "const say = (x) => console.log(JSON.stringify(x));\n" + code, encoding="utf-8")
        got = subprocess.run(["node", str(at / "t.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert got.returncode == 0, got.stderr
        return [json.loads(line) for line in got.stdout.splitlines()]
    return run


@needs_node
def test_a_page_with_nothing_to_show_is_left_out(js):
    kinds = "(s) => say(A.showPages(state(s), words).map((p) => p.kind))"
    got = js("const go = %s; go({}); go({ machines: [box(1)] }); go({ champions: [champ(1)], today: [day(1)], machines: [box(1)] });"
             "go({ champions: [champ(1)] }); go({ trophies: many(5, cup), champions: [champ(1)] });" % kinds)
    assert got[:2] == [[], []]                              # nothing at all: no show
    assert got[2] == ["start", "champion", "today"]         # no trophy page
    assert got[3] == ["start", "champion"]                  # no machine heard since the app started: the title played last
    assert got[4].count("trophy") == 3 and got[4][0] == "start"


@needs_node
def test_the_words_of_the_pages(js):
    got, = js("say(A.showPages(state({ champions: [champ(1, { who: '', player: 2, score: '1204877310', photo: '/live/photo/a.jpg' })], today: [day(1)],"
              "machines: [box(1), box(2, { game: 'Game 1' }), box(3)] }), words));")
    by = {p["id"]: p for p in got}
    assert [i for i in by if i.startswith("start")] == ["start Game 1", "start Game 3"]                 # two of a title: one page
    c = by["champion k1"]
    assert (c["who"], c["score"], c["picture"]) == ("Player 2", "1,204,877,310", "/live/photo/a.jpg")
    assert [r["who"] for r in by["today k1"]["top"]] == ["Kat", "Player 2", "Kat"]


@needs_node
def test_a_kind_comes_twice_running_only_when_the_others_are_used_up(js):
    for s, c, d, t, got in js("""for (const s of [1, 2, 4]) for (const c of [0, 1, 3, 12]) for (const d of [0, 1, 5, 12]) for (const t of [0, 1, 3])
      if (c + d + t) say([s, c, d, t, A.showPages(state({ machines: many(s, box), champions: many(c, champ), today: many(d, day), trophies: many(t, cup) }), words).map((p) => p.kind)]);"""):
        assert len(got) == s + c + d + t and got[0] == "start"
        twice = sum(a == b for a, b in zip(got, got[1:]))
        most = max(s, c, d, t)
        assert twice <= max(0, 2 * most - len(got)), (s, c, d, t, got)


@needs_node
def test_the_show_waits_for_a_quiet_minute(js):
    got = js("""const q = A.quiet(), s = state({ machines: [box(1)], today: [day(1)], champions: [champ(1)] }), on = (m) => state({ ...s, machines: [box(1, m)] });
      say([q.look(s, 5000), q.look(s, 64000), q.look(s, 65000)]);                       // the page opened with no game on
      say([q.look(on({ playing: true }), 66000), q.look(on({ playing: true }), 200000), q.look(s, 201000), q.look(s, 259000), q.look(s, 260000)]);
      const more = state({ ...s, today: [day(1), day(2)] });                             // a report alone
      say([q.look(more, 300000), q.look(more, 359000), q.look(more, 360000)]);
      const won = state({ ...more, trophies: [cup(1)] });
      say([q.look(won, 400000), q.look(won, 460000)]);
      const duel = (d) => state({ ...won, duels: [{ id: "d", state: d }] });
      say([q.look(duel("on"), 470000), q.look(duel("over"), 471000), q.look(duel("over"), 530000)]);
      q.touch(540000);
      say([q.look(won, 541000), q.look(won, 600000)]);
      say([q.look(state({ champions: [champ(1, { who: "DAV", photo: "/x" })] }), 601000)]);      // initials, a photo, midnight: no game""")
    assert got == [[False, False, True], [False, False, False, False, True], [False, False, True], [False, True], [False, False, True],
                   [False, True], [True]]


PAGES = """const long = "The Mandalorian Premium Special Edition of Somebody's Cousin Who Has Mandalorianischesturnierflipper";
const pages = [
  { kind: "start", head: "Press Start", game: "Godzilla LE" }, { kind: "start", head: "Appuyez sur Start", game: long },
  { kind: "champion", head: "Grand champion", game: "Godzilla LE", who: "KAT", score: "1,204,877,310" },
  { kind: "champion", head: "Gran campeón", game: long, who: "Bartholomew Featherstonehaugh III", score: "98.999.204.877.310" },
  { kind: "today", head: "Today's best", game: "Godzilla LE", top: [{ who: "KAT", score: "1,204,877,310" }] },
  { kind: "today", head: "Die Besten von heute", game: long, top: many(3, (i) => ({ who: ["Jürgen Großmann-Özdemir", "É", "Player 3"][i - 1], score: "98.204.877.310" })) },
  { kind: "trophy", head: "Latest trophies", title: "Tamer", who: "Kat" }, { kind: "trophy", head: "Neueste Trophäen", title: long, who: long }];
"""


@needs_node
def test_every_page_fits_every_screen(js):
    got = js(PAGES + """for (const [w, h] of [[1920, 1080], [1280, 720], [1366, 768], [1024, 768], [1024, 300], [390, 844], [1170, 2532], [820, 1180]]) for (const page of pages) {
      const g = A.gridOf(w, h), s = A.pageScene(page, g);
      if (!s) { say([w, h, page.kind, page.head, null]); continue; }
      const lit = [...s.shade].flatMap((v, i) => (v ? [[i % g.cols, Math.floor(i / g.cols)]] : []));
      const xs = lit.map((d) => d[0]), ys = lit.map((d) => d[1]), p = s.picture, lo = (a) => a.reduce((m, x) => Math.min(m, x)), hi = (a) => a.reduce((m, x) => Math.max(m, x));
      say([w, h, page.kind, page.head, [g.cols - 1 - hi(xs), g.rows - 1 - hi(ys), lo(xs), lo(ys)],
        p ? lit.filter(([x, y]) => x >= p.x && x < p.x + p.side && y >= p.y && y < p.y + p.side).length : 0, p ? [g.cols - p.x - p.side, g.rows - p.y - p.side, p.x, p.y, p.side] : [9, 9, 9, 9, 99]]);
    }""")
    assert len(got) == 64
    for w, h, kind, head, room, *more in got:
        assert room is not None, (w, h, kind, head)
        under, picture = more
        assert min(room) >= 6 and not under and min(picture[:4]) >= 6 and picture[4] >= 40, (w, h, kind, head, room, more)


@needs_node
def test_letters_without_dots_and_numbers(js):
    got = js("""const g = A.gridOf(1920, 1080), c = (more) => A.pageScene({ kind: "champion", head: "Champion", game: "Game", who: "KAT", score: "1", ...more }, g);
      say([c({ who: "Großmann" }) !== null, c({ who: "山田" }), c({ who: "Émile" }) !== null]);
      say([c({ score: "18,446,744,073,709,551,615" }), c({ score: "9,446,744,073,709" }) !== null]);
      say(A.pageScene({ kind: "start", head: "Press Start", game: "Game" }, g).blink.length > 500);""")
    assert got == [[True, None, True], [None, True], True]                    # None: the words as plain text, no score is cut


def test_the_pages_files_are_served():
    for name in ("attractshow.js", "attractshow.css"):
        assert name in PP.SHARED and os.path.isfile(os.path.join(CORE, name))
    assert {"Press Start", "Grand champion"} <= set(PP.LIVE_TEXT)


# ------------------------------------------------------------------------------------------------ the champions' photos
@pytest.fixture
def store(tmp_path):
    return CP.Store(str(tmp_path / "champion_photos"))


def jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (400, 600), (180, 120, 90)).save(out, "JPEG")
    return out.getvalue()


def _add(store, game, initials, score, name=""):
    entry, why = store.add(jpeg(), game, initials, score, name)
    assert not why
    return entry["id"]


def test_the_photo_of_that_score_comes_before_a_newer_one_of_the_player(store):
    kat = lambda e: e["initials"] == "KAT"                                                      # noqa: E731
    first = _add(store, "Godzilla LE 1.17", "KAT", 900)
    second = _add(store, "Deadpool LE 1.14", "KAT", 400)
    assert store.face("Godzilla LE 1.15", 900, kat) == first                                   # any version of the title
    assert store.face("Godzilla LE 1.17", 950, kat) == second                                  # beaten by themselves since
    assert store.face("Foo Fighters LE 1.09", 900, lambda e: False) == ""
    store.remove(second)
    assert store.face("Godzilla LE 1.17", 950, kat) == first


@pytest.fixture
def live(tmp_path, monkeypatch, store):
    """The app's live pages over real records, players and photos, without the rest of the app."""
    from types import SimpleNamespace
    from pinball_decryptor.core import live_pages
    from pinball_decryptor.webui.live_host import LiveHost
    host = LiveHost.__new__(LiveHost)
    host.records = live_pages.Records()
    people = [{"id": "p1", "name": "Kathrin", "aka": ["KAT"]}]
    host.phone = SimpleNamespace(photos=store, players=SimpleNamespace(all=lambda: people), server=None,
                                 trophies=SimpleNamespace(shown=lambda: []))
    return host


def _report(live, scores, names, game="Godzilla LE 1.17", n=1):
    live.records.heard("192.168.1.50", {"source": "PAD score feed", "game": game, "game_number": n, "game_type": "standard",
                                        "players": len(scores), "scores": scores, "names": names}, names)


def test_a_champion_gets_their_photo_and_nobody_elses(live, store):
    other = _add(store, "Deadpool LE 1.14", "ZOE", 77)
    _report(live, [900], ["Kathrin"])
    assert [c["photo"] for c in live.shown([])["champions"]] == [""]
    mine = _add(store, "Deadpool LE 1.14", "KAT", 400)                        # the same player under an older name
    assert [c["photo"] for c in live.shown([])["champions"]] == ["/live/photo/%s.jpg" % mine]
    from PIL import Image
    with Image.open(io.BytesIO(live.photo(mine))) as im:
        assert im.format == "JPEG" and im.width == im.height
    assert live.photo(other) == b""                                          # kept for the phone page, not shown to this network
    store.remove(mine)
    assert live.photo(mine) == b"" and live.shown([])["champions"][0]["photo"] == ""


def test_a_champion_without_a_name_gets_no_strangers_photo(live, store):
    _add(store, "Deadpool LE 1.14", "", 400)
    _report(live, [900], [])
    assert live.shown([])["champions"][0]["photo"] == ""


def test_the_photo_has_an_address_only_while_the_page_is_on():
    hub = LiveHub()
    hub.live_photo = lambda one: b"\xff\xd8face" if one == "0123456789ab" else b""
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    try:
        got = _ask(server, "GET", "/live/photo/0123456789ab.jpg")
        assert got[0] == 200 and got[1] == b"\xff\xd8face"
        for bad in ("ba9876543210.jpg", "0123456789ab.png", "..%2f0123456789.jpg"):
            assert _ask(server, "GET", "/live/photo/" + bad)[0] == 404
        hub.on = False
        assert _ask(server, "GET", "/live/photo/0123456789ab.jpg")[0] == 404
    finally:
        server.close()
