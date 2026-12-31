"""PAD-2669: the topper screen: what the machines' posts mean (core/topper.py), its clips, the routes that serve them
(core/phone_page.py) and the app's side (webui/live_host.py)."""

import json
import os
import shutil
import subprocess
import threading
import time

import pytest
from PIL import Image

from pinball_decryptor.core import phone_page as PP, topper as T
from pinball_decryptor.webui import live_host
from tests.test_pad2292_phone_page import _ask, _wait
from tests.test_pad2608_live_pages import A, B, GAME, _maker, high, host, live, report     # noqa: F401 - host is a fixture

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def moments(clock):
    return T.Moments(clock)


def whats(moments, machine=""):
    return [m["what"] for m in moments.view(machine, within=1e9)]


def clip(n, kind="video"):
    return {"id": "%016x" % n, "kind": kind, "name": "%d.mp4" % n, "seconds": 2}


@pytest.fixture
def top(tmp_path, clock):
    t = T.Topper(str(tmp_path / "topper"), clock=clock)
    os.makedirs(t.folder)
    return t


def put(top, key, what, n, mode=""):
    c = clip(n)
    with open(os.path.join(top.folder, c["id"] + ".mp4"), "wb") as f:
        f.write(bytes(range(256)) * 4)
    top.put(key, what, mode, c)
    return c["id"]


# ------------------------------------------------------------------------------------------------ the moments
def test_a_whole_game(moments):
    for doc in (live("game_start"), live("player_score", scores=[5]), live("mode_start", mode="KAIJU RUSH"),
                live("mode_end", mode="KAIJU RUSH"), live("game_end", scores=[9]), report([9])):
        moments.heard(A, doc)
    assert whats(moments) == ["start", "mode", "over"]


def test_a_start_sent_twice_is_one_and_the_same_number_later_is_another(moments, clock):
    moments.heard(A, live("game_start"))
    clock.now += 2
    moments.heard(A, live("game_start"))
    assert whats(moments) == ["start"]
    clock.now += 60                                         # the machine was switched off and on: its numbers start again
    moments.heard(A, live("game_start"))
    assert whats(moments) == ["start", "start"]


def test_a_feed_with_nothing_but_reports(moments):
    moments.heard(A, report([9]))
    moments.heard(A, report([9]))                           # the relay sent it again
    moments.heard(A, report([12], 2))
    assert whats(moments) == ["over", "over"]


def test_an_old_report_does_not_end_the_game_being_played(moments):
    moments.heard(A, live("game_start", 5))
    moments.heard(A, report([9], 4))
    assert whats(moments) == ["start"]
    moments.heard(A, live("mode_start", 5, mode="X"))
    assert whats(moments) == ["start", "mode"]


def test_a_high_score_counts_once_a_game(moments):
    moments.heard(A, live("game_start"))
    moments.heard(A, live("game_end"))
    moments.heard(A, high(1, 900, "AAA"))
    moments.heard(A, high(2, 800, "BBB"))
    assert whats(moments) == ["start", "over", "high"]


def test_beating_the_champion_counts_only_where_the_machine_cant_say(moments):
    moments.asked(A, "table")
    moments.asked(B, "ask")
    for at in (A, B):
        moments.heard(at, live("game_start"))
        moments.heard(at, report([900]), beat=True)
    assert whats(moments, A) == ["start", "over"]
    assert "high" in whats(moments, B)


def test_a_mode_after_the_game_is_not_played_and_an_app_opened_mid_game_catches_up(moments):
    moments.heard(A, live("mode_start", 3, mode="X"))       # its start was before the app
    moments.heard(A, live("game_end", 3))
    moments.heard(A, live("mode_start", 3, mode="Y"))
    assert whats(moments) == ["mode", "over"]


def test_moments_are_per_machine_and_go_away(moments, clock):
    moments.heard(A, live("game_start"))
    moments.heard(B, live("game_start"))
    moments.show(clip(1))
    assert [m["what"] for m in moments.view(A)] == ["start", "try"]
    clock.now += 31
    assert moments.view(A) == []


def test_junk_from_the_network_is_harmless(moments):
    for doc in ({}, {"event": 7}, {"event": "mode_start", "mode": ["x"]}, {"event": "game_start", "game": None, "game_number": "z"},
                {"scores": "x"}):
        moments.heard(A, doc)
    for n in range(200):
        moments.heard("10.0.0.%d" % n, live("game_start"))
    assert len(moments.view()) <= T.Moments.MOST and len(moments._games) <= T.Moments.MOST_MACHINES


# ------------------------------------------------------------------------------------------------ which clip
def test_a_games_own_clip_comes_before_every_games(top):
    every, own = put(top, T.ANY, "start", 1), None
    top.heard(A, live("game_start"))
    assert [m["clip"]["id"] for m in top.shown()["moments"]] == [every]
    key = top.games()[0][0]
    own = put(top, key, "start", 2)
    assert [m["clip"]["id"] for m in top.shown()["moments"]] == [own]
    top.put(key, "start", "", None)
    assert [m["clip"]["id"] for m in top.shown()["moments"]] == [every]


@pytest.mark.parametrize("sent, plays", [("KAIJU RUSH", True), ("Kaiju Rush", True), ("KAIJU", False),
                                         ("STORM SURGE", False)])
def test_a_modes_clip(top, sent, plays):
    put(top, T.ANY, "mode", 1, "KAIJU RUSH")
    top.heard(A, live("game_start"))
    top.heard(A, live("mode_start", mode=sent))
    assert bool(top.shown()["moments"]) is plays


def test_a_mode_name_the_machine_cut_short_still_plays(top):
    name = "The Great Big Attack of the Many Headed Monster"
    put(top, T.ANY, "mode", 1, name)
    top.heard(A, live("game_start"))
    top.heard(A, live("mode_start", mode=name.encode()[:39].decode()))
    assert len(top.shown()["moments"]) == 1


def test_the_waiting_clip_a_missing_file_and_every_clip_to_fetch(top):
    assert top.shown() == {"wait": None, "moments": [], "ahead": [], "sound": False, "any": False}
    wait, over = put(top, T.ANY, "wait", 1), put(top, T.ANY, "over", 2)
    shown = top.shown()
    assert shown["wait"] == {"id": wait, "kind": "video", "size": 1024}
    assert {c["id"] for c in shown["ahead"]} == {wait, over}
    os.remove(top.file(over)[0])
    top.heard(A, report([5]))
    assert top.shown()["moments"] == [] and top.shown()["wait"]["id"] == wait


def test_two_machines_with_a_screen_each(top):
    top.heard(A, live("game_start"))
    top.heard(B, live("game_start", game="Dune"))
    a, b = (put(top, k, "wait", n) for n, k in enumerate((T.title_of(GAME), T.title_of("Dune")), 1))
    assert (top.shown(A)["wait"]["id"], top.shown(B)["wait"]["id"]) == (a, b)
    assert len(top.shown(A)["moments"]) == 0


def test_kept_and_read_again_with_rubbish_left_out(top):
    put(top, T.ANY, "start", 1)
    put(top, T.ANY, "mode", 2, "KAIJU RUSH")
    top.heard(A, live("game_start"))
    top.sound, top.machine = True, A
    kept = json.loads(json.dumps(top.keep()))
    assert T.Topper(top.folder, kept).keep() == kept
    kept["sets"][""]["clips"]["over"] = {"id": "../../secret", "kind": "video"}
    kept["sets"][""]["clips"]["high"] = 7
    kept["games"]["x"] = []
    again = T.Topper(top.folder, kept)
    assert set(again.clips("")[0]) == {"start"} and [k for k, _ in again.games()] == [k for k, _ in top.games()]
    for junk in (None, [], {"sets": 3, "games": "x", "of": []}, {"sets": {"": None}}):
        assert not T.Topper(top.folder, junk).shown()["any"]


def test_files_nobody_uses_are_removed_and_nothing_else(top):
    used, old = put(top, T.ANY, "start", 1), time.time() - 7200
    for name in ("%016x.mp4" % 5, "%016x-small.jpg" % 5, "%016x.part.mp4" % 6, "%016x.mp4" % 7, "holiday.mp4"):
        with open(os.path.join(top.folder, name), "wb"):
            pass
        if not name.startswith("%016x" % 7):                # that one is new: another window is making it
            os.utime(os.path.join(top.folder, name), (old, old))
    os.utime(top.file(used)[0], (old, old))
    top.sweep()
    assert sorted(os.listdir(top.folder)) == sorted([used + ".mp4", "%016x.mp4" % 7, "holiday.mp4"])


def test_a_clip_used_twice_is_not_deleted_with_the_first(top):
    one = put(top, T.ANY, "start", 1)
    top.put(T.ANY, "over", "", clip(1))
    top.put(T.ANY, "start", "", None)
    assert os.path.exists(top.file(one)[0])
    top.put(T.ANY, "over", "", None)
    assert top.file(one) is None and os.listdir(top.folder) == []


# ------------------------------------------------------------------------------------------------ making a clip
def video(path, seconds=1, size="320x180", *more):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=%s:r=25:d=%s" % (size, seconds), *more, path],
                   check=True)
    return path


def frames(path, at=0.0):
    out = path + ".png"
    subprocess.run([FFMPEG, "-y", "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", out], check=True)
    with Image.open(out) as im:
        return im.convert("RGB").copy()


@needs_ffmpeg
def test_a_video_becomes_an_mp4_every_browser_plays(tmp_path):
    seen, folder = [], str(tmp_path / "out")
    got = T.convert(video(str(tmp_path / "in put.mkv"), 1, "2560x1440", "-pix_fmt", "yuv444p"), folder, seen.append)
    path = os.path.join(folder, got["id"] + ".mp4")
    said = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True).stderr
    assert "h264" in said and "yuv420p" in said and "1920x1080" in said
    assert got["kind"] == "video" and got["name"] == "in put.mkv" and 0.8 < got["seconds"] < 1.3
    with open(path, "rb") as f:
        head = f.read()
    assert head.index(b"moov") < head.index(b"mdat")        # it plays before all of it is here
    assert sorted(os.listdir(folder)) == sorted([got["id"] + ".mp4", got["id"] + "-small.jpg"])
    assert all(0 <= p <= 100 for p in seen)


@needs_ffmpeg
def test_a_moving_gif_with_a_see_through_background(tmp_path):
    ims = []
    for n in range(4):
        im = Image.new("RGBA", (101, 61), (0, 0, 0, 0))
        im.paste((255, 0, 0, 255), (10 + 10 * n, 10, 60 + 10 * n, 50))
        ims.append(im)
    src = str(tmp_path / "a.gif")
    ims[0].save(src, save_all=True, append_images=ims[1:], duration=100, loop=0, disposal=2)
    got = T.convert(src, str(tmp_path / "out"))
    assert got["kind"] == "video" and got["seconds"] >= T.GIF_SECONDS - 0.5
    im = frames(str(tmp_path / "out" / (got["id"] + ".mp4")), 0.05)
    assert max(im.getpixel((3, 3))) < 40                    # black, not the colour that lay under the see-through part
    r, g, b = im.getpixel((45, 30))
    assert r > 180 and g < 70 and b < 70


@pytest.mark.parametrize("name, mode, size", [("a.png", "RGBA", (3000, 1000)), ("a.bmp", "RGB", (64, 64)), ("a.gif", "P", (50, 20))])
def test_a_picture(tmp_path, name, mode, size):
    src = str(tmp_path / name)
    Image.new(mode, size).save(src)
    got = T.convert(src, str(tmp_path / "out"))
    assert got["kind"] == "picture"
    with Image.open(str(tmp_path / "out" / (got["id"] + ".jpg"))) as im:
        assert im.format == "JPEG" and im.mode == "RGB" and max(im.size) <= T.MOST_PICTURE


def test_a_file_that_is_neither(tmp_path):
    src = tmp_path / "notes.mp4"
    src.write_text("hello")
    with pytest.raises(T.ClipError):
        T.convert(str(src), str(tmp_path / "out"))
    assert os.listdir(tmp_path / "out") == []


@needs_ffmpeg
def test_stopped_half_way(tmp_path):
    src = video(str(tmp_path / "a.mp4"), 20, "1280x720", "-preset", "ultrafast")
    assert T.convert(src, str(tmp_path / "out"), cancel=lambda: True) is None
    assert os.listdir(tmp_path / "out") == []


# ------------------------------------------------------------------------------------------------ the routes
@pytest.mark.parametrize("header, part", [
    (None, (0, 99, False)), ("bytes=0-", (0, 99, True)), ("bytes=0-1", (0, 1, True)), ("bytes=90-500", (90, 99, True)),
    ("bytes=-10", (90, 99, True)), ("bytes=-500", (0, 99, True)), ("bytes=100-", None), ("bytes=5-2", None),
    ("bytes=-0", None), ("bytes=-", (0, 99, False)), ("bytes=0-1,5-6", (0, 99, False)), ("lines=1-2", (0, 99, False))])
def test_which_part(header, part):
    assert PP.part_of(header, 100) == part


@pytest.fixture
def on(host):                                               # noqa: F811
    h = host()
    h.live.do("turn", True)
    _wait(lambda: h.address())
    os.makedirs(h.live.topper.folder, exist_ok=True)
    return h


def get(h, path, method="GET", **headers):
    return _ask(h.server, method, path, key=None, **headers)


def test_a_clip_whole_and_in_parts(on):
    one = put(on.live.topper, T.ANY, "start", 1)
    data = bytes(range(256)) * 4
    code, body, head = get(on, "/live/clip/" + one)
    assert (code, body, head["Content-Type"], head["Accept-Ranges"]) == (200, data, "video/mp4", "bytes")
    code, body, head = get(on, "/live/clip/" + one, Range="bytes=0-1")
    assert (code, body, head["Content-Range"]) == (206, data[:2], "bytes 0-1/1024")
    code, body, head = get(on, "/live/clip/" + one, Range="bytes=2000-")
    assert (code, head["Content-Range"]) == (416, "bytes */1024")
    code, body, head = get(on, "/live/clip/" + one, "HEAD")
    assert (code, body, head["Content-Length"]) == (200, b"", "1024")


@pytest.mark.parametrize("name", ["", "0", "../settings.json", "..%2f..%2fsettings.json", "%016x" % 9, "%016x.mp4" % 1])
def test_nothing_but_a_known_clip(on, name):
    put(on.live.topper, T.ANY, "start", 1)
    assert get(on, "/live/clip/" + name)[0] == 404


def test_the_page_and_what_it_may_load(on):
    code, body, head = get(on, "/topper")
    assert code == 200 and b"/live/topper.js" in body
    assert "media-src 'self' blob:" in head["Content-Security-Policy"]
    assert "media-src" not in get(on, "/tv")[2]["Content-Security-Policy"]
    for name in ("topper.js", "topper.css"):
        assert get(on, "/live/" + name)[0] == 200
    on.live.do("turn", False)
    _wait(lambda: not on.serving())


def test_the_page_hears_of_a_moment_at_once(on):
    one = put(on.live.topper, T.ANY, "mode", 1, "KAIJU RUSH")
    first = json.loads(get(on, "/live/topper?after=0")[1])
    _ask(on.server, "POST", "/scores", live("game_start"), key=None)
    rev, got = json.loads(get(on, "/live/topper?after=%d" % first["rev"])[1])["rev"], []

    def wait():
        got.append((json.loads(get(on, "/live/topper?after=%d" % rev)[1]), time.monotonic()))
    t = threading.Thread(target=wait)
    t.start()
    time.sleep(0.3)
    sent = time.monotonic()
    assert _ask(on.server, "POST", "/scores", live("mode_start", mode="KAIJU RUSH", kind="mode"), key=None)[0] in (200, 204)
    t.join(10)
    assert [m["clip"]["id"] for m in got[0][0]["moments"]] == [one] and got[0][1] - sent < 0.5


def test_a_machine_asks_for_the_champions_with_only_these_pages_on(on):
    assert get(on, "/champions?game=Dune&scores=table")[0] == 200     # else its high scores are never sent
    assert on.live.topper.moments._tells == {"127.0.0.1": True}


# ------------------------------------------------------------------------------------------------ the app's side
def picked(monkeypatch, path):
    monkeypatch.setattr(live_host.compat.filedialog, "askopenfilename", lambda **k: path)


def row(h, what, mode=""):
    h.live.publish()
    return next(r for r in h.net.state["live"]["topper"]["rows"] if (r["what"], r["mode"]) == (what, mode))


def test_pick_try_and_remove(on, host, monkeypatch, tmp_path):                      # noqa: F811
    src = str(tmp_path / "Hello.png")
    Image.new("RGB", (64, 36), "red").save(src)
    picked(monkeypatch, src)
    assert on.live.do("topper_pick", "start")
    _wait(lambda: row(on, "start")["clip"])
    assert row(on, "start")["clip"]["name"] == "Hello.png" and os.path.isfile(row(on, "start")["clip"]["thumb"])
    assert on.live.do("topper_show", "start") and len(on.live.topper.shown()["moments"]) == 1
    assert row(host(), "start")["clip"]["name"] == "Hello.png"                      # the app was closed and opened
    assert on.live.do("topper_clear", "start")
    assert row(on, "start")["clip"] is None and os.listdir(on.live.topper.folder) == []


@needs_ffmpeg
def test_a_file_that_cant_be_used_says_why(on, monkeypatch, tmp_path):
    src = tmp_path / "x.mp4"
    src.write_text("no")
    picked(monkeypatch, str(src))
    on.live.do("topper_pick", "over")
    assert _wait(lambda: row(on, "over")["why"]) in (T.NOT_READ, T.NOT_MADE)


@pytest.mark.parametrize("what, mode", [("nope", ""), ("start", "X"), ("mode", ""), ("mode", 7), ("mode", "x" * 81), (None, "")])
def test_moments_that_are_none(on, what, mode):
    for do in ("topper_pick", "topper_clear", "topper_show"):
        assert not on.live.do(do, what, mode)


def test_a_mode_that_was_played_can_be_given_a_clip(on):
    on.score_posted(A, live("game_start"))
    on.score_posted(A, live("mode_start", mode="KAIJU RUSH"))
    key = on.live.topper.games()[0][0]
    on.live.do("topper_game", key)
    on.live.publish()
    assert on.net.state["live"]["topper"]["others"] == ["KAIJU RUSH"]
    on.live.do("topper_game", "no such game")
    assert on.live._game == T.ANY


def test_settings_from_before_the_topper(host):                                     # noqa: F811
    with open(live_host.settings_path(), "w", encoding="utf-8") as f:
        json.dump({"on": False, "machine": A, "records": {}}, f)
    h = host()
    assert h.live.machine == A and not h.live.topper.shown()["any"]


@pytest.mark.parametrize("words, key, same", [("godzilla le", "godzilla", True), ("Godfather-v02.03", "thegodfather", True),
                                              ("dune", "godzilla", False), ("", "godzilla", False)])
def test_whether_the_open_project_is_that_game(words, key, same):
    assert live_host.is_game(words, key) is same


# ------------------------------------------------------------------------------------------------ every maker's own posts
@pytest.mark.parametrize("name", ["stern", "jjp", "spooky", "bof", "pb", "cgc", "ap", "dp"])
def test_each_makers_game_plays_its_clips(moments, name):
    """A game as that maker's score feed describes its posts, through the check every post goes through."""
    m, board = _maker(name), PP.ScoreBoard()
    now, sample = m.LIVE_SAMPLE, dict(m.SAMPLE, game_type="", challenge="")
    tells = name != "cgc"                                   # a Chicago Gaming machine can't say who put initials in
    moments.asked(A, "table" if tells else "ask")
    for doc in (dict(now, event="game_start"), dict(now, event="mode_start", mode="KAIJU RUSH", kind="mode"),
                dict(now, event="mode_end", mode="KAIJU RUSH", kind="mode"), dict(now, event="game_end"),
                dict(sample, game_number=now["game_number"])):
        assert board.take(A, doc)
        moments.heard(A, doc, beat="event" not in doc and not tells)
    if tells:
        moments.heard(A, dict(high("AMY", max(sample["scores"]), "AMY"), game=now["game"], game_number=now["game_number"]))
    assert whats(moments) == ["start", "mode", "over", "high"]


def test_spike1s_reports_play_the_clips_it_can(moments):
    """Without its live tick a Spike 1 machine only sends finished games."""
    from pinball_decryptor.plugins.stern import spike1_score_feed as S1F
    assert PP.ScoreBoard().take(A, S1F.SAMPLE)
    moments.heard(A, S1F.SAMPLE, beat=True)
    assert whats(moments) == ["over", "high"]
