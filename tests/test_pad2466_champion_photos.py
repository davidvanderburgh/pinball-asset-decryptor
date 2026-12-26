"""PAD-2466: a photo taken on the phone after a high score, for the machine to show in attract."""
import io
import json
import threading

import pytest
from PIL import Image

from pinball_decryptor.core import champion_photos as CP, league, phone_page as PP
from tests.test_pad2292_phone_page import _ask, _host, _on, _wait, app  # noqa: F401 - app is a fixture

ASK = "/champions?game=Godzilla%20LE%201.16&scores="


def photo(size=(300, 400), exif=False, colour=(200, 40, 40)):
    im, out = Image.new("RGB", size, colour), io.BytesIO()
    kw = {}
    if exif:
        e = Image.Exif()
        e[0x0112] = 6                                       # held sideways
        e[0x010F] = "SecretPhone"
        e.get_ifd(0x8825)[1] = "N"
        kw = {"exif": e.tobytes()}
    im.save(out, "JPEG", **kw)
    return out.getvalue()


def high(score=5000, player=1, initials="ANN", number=7, **kw):
    return dict(source="PAD score feed", v=1, event="high_score", game="Godzilla LE 1.16", game_number=number, player=player,
                initials=initials, score=score, **kw)


def report(scores, number=7):
    return dict(source="PAD score feed", v=1, game="Godzilla LE 1.16", game_number=number, players=len(scores), scores=scores)


# ------------------------------------------------------------------------------------------------ the store
def test_a_photo_is_kept_upright_and_says_nothing_else(tmp_path):
    s = CP.Store(str(tmp_path / "p"))
    entry, why = s.add(photo(exif=True), "Godzilla LE 1.16", "ANN", 5000, "Anna")
    raw = (tmp_path / "p" / (entry["id"] + ".jpg")).read_bytes()
    assert not why and b"SecretPhone" not in raw and b"Exif" not in raw
    with Image.open(io.BytesIO(raw)) as im:
        assert im.size == (400, 300) and not im.getexif()
    again = CP.Store(str(tmp_path / "p")).all()
    assert again == s.all() and again[0]["game"] == "Godzilla LE" and again[0]["score"] == 5000


@pytest.mark.parametrize("data", [b"", b"hello", photo()[:300], b"\x89PNG\r\n\x1a\n" + b"0" * 60, photo((8, 8))])
def test_what_is_no_photo_is_refused(tmp_path, data):
    s = CP.Store(str(tmp_path / "p"))
    assert s.add(data, "G", "A", 1) == (None, CP.NOT_A_PHOTO) and not s.all()


def test_a_png_is_not_taken_for_a_jpeg_and_a_huge_one_is_not_opened(tmp_path, monkeypatch):
    out = io.BytesIO()
    Image.new("RGB", (50, 50)).save(out, "PNG")
    s = CP.Store(str(tmp_path))
    assert s.add(out.getvalue(), "G", "A", 1)[0] is None
    monkeypatch.setattr(CP, "MOST_PIXELS", 1000)
    assert s.add(photo(), "G", "A", 1)[0] is None


def test_a_removed_photo_is_gone_everywhere(tmp_path):
    s = CP.Store(str(tmp_path))
    one, two = (s.add(photo(), "Godzilla LE", i, 10 * n)[0]["id"] for n, i in enumerate(("ANN", "BOB"), 1))
    assert s.picture(one, 640, 360, "jpg") and s.listing("godzilla le 1.17").decode().split("\n")[1:3] == [two, one]
    was = s.listing("Godzilla LE")
    assert s.remove(one) and not s.remove(one)
    assert s.picture(one, 640, 360, "jpg") == b"" and s.listing("Godzilla LE") != was
    assert not (tmp_path / (one + ".jpg")).exists() and [e["id"] for e in CP.Store(str(tmp_path)).all()] == [two]


def test_full_is_said(tmp_path, monkeypatch):
    monkeypatch.setattr(CP, "MOST_PHOTOS", 1)
    s = CP.Store(str(tmp_path))
    assert s.add(photo(), "G", "A", 1)[0] and s.add(photo(), "G", "A", 2) == (None, CP.FULL)


def test_a_spoiled_index_is_no_crash(tmp_path):
    for text in ("", "[]", '{"photos": 3}', '{"photos": [{"id": "../../x", "game": "G", "score": 1}, 4]}'):
        (tmp_path / "photos.json").write_text(text)
        assert CP.Store(str(tmp_path)).all() == []


def test_the_pictures_a_machine_gets(tmp_path):
    s = CP.Store(str(tmp_path))
    one = s.add(photo(), "G", "J\u00f6E", 98_402_118_900, "\u5f20\u4f1f")[0]["id"]
    for kind, w, h in (("jpg", 1366, 768), ("png", 640, 480)):
        with Image.open(io.BytesIO(s.picture(one, w, h, kind))) as im:
            assert im.size == (w, h)
    assert s.picture(one, 1360, 768, "padgfx")[:6] == b"PADGFX"[:6] or s.picture(one, 1360, 768, "padgfx")[:4] == b"PGFX"
    for w, h, kind in ((9999, 10, "jpg"), (640, 480, "exe"), (1, 1, "png")):
        assert s.picture(one, w, h, kind) == b""


# ------------------------------------------------------------------------------------------------ the offers
def test_a_high_score_is_offered_once_and_a_failed_photo_can_be_tried_again(tmp_path):
    s = CP.Store(str(tmp_path))
    o = CP.Offers(s)
    assert o.heard("a", high(player=2), ["Anna", "Bob"]) and not o.heard("a", high(player=2))
    one = o.waiting()[0]
    assert (one["initials"], one["name"], one["score"]) == ("ANN", "Bob", 5000)
    assert o.take(one["id"], b"junk")[0] is None and o.waiting() == [one]
    assert o.take(one["id"], photo(), "ZZZ")[0]["initials"] == "ANN"      # the machine's own word stands
    assert o.take(one["id"], photo()) == (None, CP.GONE) and not o.heard("a", high(player=2))


@pytest.mark.parametrize("doc", [None, [], high(score=0), high(score="5"), high(score=True), dict(high(), source="x"),
                                 dict(high(), game=None), dict(high(), event="ball_start")])
def test_junk_makes_no_offer(tmp_path, doc):
    assert not CP.Offers(CP.Store(str(tmp_path))).heard("a", doc)


def test_a_machine_that_cant_read_its_table_is_offered_from_the_report(tmp_path):
    s = CP.Store(str(tmp_path))
    o = CP.Offers(s)
    assert not o.heard("a", report([10, 900]))              # it never asked for photos
    o.asked("a", "table")
    assert not o.heard("a", report([10, 900]))              # it says itself when there is one
    o.asked("a", "ask")
    assert o.heard("a", report([10, 900]))
    one = o.waiting()[0]
    assert (one["player"], one["initials"], one["score"]) == (2, "", 900)
    assert o.take(one["id"], photo(), " bo b ")[0]["initials"] == "bo b"
    assert not o.heard("a", report([900], 8)) and o.heard("a", report([901], 9)) and not o.heard("a", report([0], 10))


def test_an_old_offer_goes(tmp_path):
    now = [0.0]
    o = CP.Offers(CP.Store(str(tmp_path)), clock=lambda: now[0])
    for n in range(CP.MOST_OFFERS + 3):
        o.heard("a", high(score=n + 1))
    assert len(o.waiting()) == CP.MOST_OFFERS
    now[0] = CP.OFFER_LIFE + 1
    assert o.waiting() == []


# ------------------------------------------------------------------------------------------------ the scores stay right
def test_a_late_high_score_does_not_set_a_game_playing():
    b = PP.ScoreBoard()
    b.take("a", dict(report([5]), event="game_start"))
    b.take("a", dict(report([5]), event="game_end"))
    b.take("a", report([5]))
    before = b.view()
    assert b.take("a", high()) and b.view() == before
    assert PP.ScoreBoard().take("a", high())


def test_the_league_leaves_it_alone():
    n = league.Night()
    assert n.take("a", high()) == ("", None) and not n._alive


# ------------------------------------------------------------------------------------------------ over the network
def test_a_photo_from_the_score_to_the_machine(app):  # noqa: F811
    with app.open(mfr="stern") as w:
        key = _on(w).split("#k=")[1]
        phone = _host(w)
        server = phone.server
        assert _ask(server, "POST", "/scores", high(), key=None)[0] == 204
        offer = json.loads(_ask(server, "GET", "/p/state", key=key)[1])["offers"][0]
        assert (offer["initials"], offer["score"]) == ("ANN", "5000")
        head = {PP.OFFER_HEADER: offer["id"], PP.INITIALS_HEADER: "", "Content-Type": "image/jpeg"}
        assert _ask(server, "POST", "/p/photo", photo(), key=None, **head)[0] == 403
        assert _ask(server, "POST", "/p/photo", photo(), key=key, **dict(head, **{"Content-Type": "text/plain"}))[0] == 415
        assert _ask(server, "POST", "/p/photo", b"", key=key, **dict(head, **{"Content-Length": str(CP.MOST_BYTES + 1)}))[0] == 413
        assert json.loads(_ask(server, "POST", "/p/photo", b"nothing", key=key, **head)[1]) == {"ok": False, "reason": CP.NOT_A_PHOTO}
        assert _ask(server, "GET", ASK + "table", key=None)[1].split()[2] == b"0"
        assert json.loads(_ask(server, "POST", "/p/photo", photo(), key=key, **head)[1])["ok"] is True
        assert json.loads(_ask(server, "GET", "/p/state", key=key)[1])["offers"] == []

        magic, _rev, count, one = _ask(server, "GET", ASK + "table", key=None)[1].decode().split()
        assert (magic, count) == ("PADPHOTOS1", "1")
        at = "/champions/%s/1360x768.jpg" % one
        code, body, headers = _ask(server, "GET", at, key=None)
        assert code == 200 and headers["Content-Type"] == "image/jpeg" and body[:2] == b"\xff\xd8"
        assert _ask(server, "GET", ASK.replace("Godzilla", "Jaws"), key=None)[1].split()[2] == b"0"
        for bad in ("/champions/../x", "/champions/%s/1360x768.exe" % one, "/champions/%s" % one, "/championsx"):
            assert _ask(server, "GET", bad, key=None)[0] == 404
        assert _ask(server, "GET", "/champions", key=None)[0] == 400
        assert _ask(server, "GET", at, key=None, Host="evil.example")[0] == 403

        shown = _wait(lambda: w.state("network")["champions"])
        assert shown[0]["initials"] == "ANN" and shown[0]["score"] == "5,000" and shown[0]["thumb"].startswith("data:image/jpeg")
        w.answer("askyesno", False) if hasattr(w, "answer") else None
        phone.remove_photo(one)
        assert _ask(server, "GET", at, key=None)[0] == 404 and w.state("network")["champions"] == []

        _ask(server, "POST", "/scores", high(number=8), key=None)
        offer = json.loads(_ask(server, "GET", "/p/state", key=key)[1])["offers"][0]
        assert _ask(server, "POST", "/p/photo/skip", {"offer": offer["id"]}, key=None)[0] == 403
        _ask(server, "POST", "/p/photo/skip", {"offer": offer["id"]}, key=key)
        assert json.loads(_ask(server, "GET", "/p/state", key=key)[1])["offers"] == []
        w.call("network.phone_set", False)


def test_two_phones_one_photo(tmp_path):
    o = CP.Offers(CP.Store(str(tmp_path)))
    o.heard("a", high())
    one, got = o.waiting()[0]["id"], []
    go = [threading.Thread(target=lambda: got.append(o.take(one, photo())[0])) for _ in range(4)]
    [t.start() for t in go]
    [t.join() for t in go]
    assert sum(e is not None for e in got) == 1


def test_who_has_it():
    from types import SimpleNamespace as N
    assert CP.offered(N(key="jjp", capabilities=None)) and not CP.offered(N(key="cgc", capabilities=None))
