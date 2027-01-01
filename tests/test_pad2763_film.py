"""PAD-2763: Save a video shows the game being filmed: the picture, the line and where the replay is on it
(webui/emulate_clip.py, core/game_clip.film_line, clipcap.py's live picture, cliprelay.sh, mreplay_film.js)."""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import game_clip as GC, machine_replay as MR
from tests.test_pad2469_game_clip import NIL, NS, TWO, _card, _mr, _spool, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
sys.path.insert(0, RIG)
import clipcap  # noqa: E402

FILM_JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "mreplay_film.js")


def _game(text):
    return MR.games_in(text)[0]


# ---- the line: balls and big scores ------------------------------------------------------------
def test_the_line_has_every_ball_and_no_big_score_where_only_the_ball_ends_say_one():
    line = GC.film_line(_game(TWO))
    assert [b[2:4] for b in line["balls"]] == [[1, 1], [1, 2], [2, 1], [2, 2]]
    assert line["balls"][0][:2] == [0, 30000] and line["big"] == []
    assert GC.film_line(_game(NIL))["big"] == []


def _board(scores, ends=()):
    return GC.Board(scores, list(ends), True)


def test_big_scores_are_the_largest_gains_with_the_close_ones_joined():
    b = _board([(11000, 1, 100), (20000, 1, 50100), (21500, 1, 90100), (30000, 1, 90200), (40000, 1, 190200)])
    assert GC.big_scores(b, 10000) == [[10000, 1, 90000], [30000, 1, 100000]]       # the crumbs are left out
    many = _board([(10000 + 5000 * i, 1, 1000 * i) for i in range(1, 21)])
    assert len(GC.big_scores(many, 10000)) == GC.BIG_MOST


def test_a_record_that_gains_only_at_the_ball_ends_has_no_big_scores():
    ends = [(40000, 1), (70000, 2)]
    assert GC.big_scores(_board([(40000, 1, 5000), (70100, 2, 9000)], ends), 10000) == []
    got = GC.big_scores(_board([(25000, 1, 4000), (40000, 1, 5000)], ends), 10000)
    assert [15000, 1, 4000] in got


# ---- where the replay is -----------------------------------------------------------------------
class _Clip:
    """The card's clip state without a window."""

    def __new__(cls, tmp_path, a=20000, b=50000):
        from pinball_decryptor.webui.emulate_clip import ClipMixin

        class C(ClipMixin):
            def _mr_push(self, **kw):
                self._mr.update(kw)
        c = C.__new__(C)
        c._mr, c._mr_paths = {}, {"out": str(tmp_path)}
        c._clip_init()
        c._clip_game = _game(TWO)
        c._clip_cut = GC.Cut("part", a, b)
        c._mr["clip"] = dict(state="replay", take=1, line="", **c._CLIP_IDLE)
        return c


def test_the_line_stands_where_the_replay_is_however_old_the_look(tmp_path, monkeypatch):
    c, now = _Clip(tmp_path), [1000.0]
    monkeypatch.setattr("pinball_decryptor.webui.emulate_clip.time.monotonic", lambda: now[0])
    # the rig's clock is 900 s behind this one's; the replay goes 4 times as fast as the game
    c._clip_at(4000, dict(mono=100.0, speed=4.0))
    assert (c._mr["clip"]["at_ms"], c._mr["clip"]["speed"], c._mr["clip"]["rec"]) == (4000, 4.0, False)
    now[0] = 1001.5                                 # this state was written 0.5 s before it was read
    c._clip_at(8000, dict(mono=101.0, speed=4.0))
    assert c._mr["clip"]["at_ms"] == 10000 and c._mr["clip"]["rec"] is True
    assert c._mr["clip"]["line"] == "Recording: 0:00 of 0:30"
    now[0] = 1030.0                                 # never past the end of the stretch
    c._clip_at(39900, dict(mono=130.0, speed=4.0, done=True))
    assert c._mr["clip"]["at_ms"] <= 40000


def test_a_paused_replay_holds_the_line(tmp_path):
    c = _Clip(tmp_path)
    c._clip_at(4000, dict(mono=5.0, speed=4.0, paused=True))
    assert c._mr["clip"]["speed"] == 0.0 and c._mr["clip"]["at_ms"] == 4000


def test_starting_over_puts_the_line_back_and_forgets_the_first_try(tmp_path):
    c = _Clip(tmp_path)
    (tmp_path / "clip_live.jpg").write_bytes(b"old")
    c._clip_at(15000, dict(mono=50.0, speed=4.0))
    assert c._mr["clip"]["pic"].endswith("clip_live.jpg")
    c._clip_again()
    clip = c._mr["clip"]
    assert (clip["at_ms"], clip["pic"], clip["again"], clip["take"], clip["rec"]) == (None, "", True, 2, False)
    c._clip_at(15000, dict(mono=50.0, speed=4.0))           # the given-up run's state file, still there
    assert c._mr["clip"]["at_ms"] is None
    (tmp_path / "clip_live.png").write_bytes(b"new")
    c._clip_at(300, dict(mono=60.0, speed=1.0))
    assert c._mr["clip"]["at_ms"] == 300 and c._mr["clip"]["pic"].endswith("clip_live.png")


def test_the_newest_picture_is_shown(tmp_path):
    from pinball_decryptor.webui.emulate_clip import ClipMixin
    assert ClipMixin._clip_pic(str(tmp_path)) == ""
    for i, n in enumerate(("clip_live.png", "clip_live.jpg")):
        (tmp_path / n).write_bytes(b"x")
        os.utime(tmp_path / n, (100 + i, 100 + i))
        assert ClipMixin._clip_pic(str(tmp_path)).endswith(n)


def test_stop_ends_the_motion_and_the_done_card_names_its_video(tmp_path, monkeypatch):
    seen = {}

    def compose(folder, game, out, title, cancel=None, progress=None, preview=""):
        seen["preview"] = preview
        with open(os.path.join(preview, "000001.jpg"), "wb") as f:
            f.write(b"one")
        with open(os.path.join(preview, "000002.jpg"), "wb") as f:      # still being written
            f.write(b"two")
        progress(0.25)
        time.sleep(0.5)
        progress(0.5)
        time.sleep(0.3)
        seen["clip"] = dict(seen["w"].state(NS)["mreplay"]["clip"])
        with open(out, "wb") as f:
            f.write(b"video")
        return dict(seconds=4.0, sound=True, lights=True)
    monkeypatch.setattr(GC, "compose", compose)
    with web_app(tmp_path, mfr="stern") as w:
        seen["w"] = w
        _card(w, tmp_path, monkeypatch)
        assert _mr(w)["clip"]["tl"]["balls"]
        w.answers[:] = [str(tmp_path / "a.mp4")]
        assert w.call(NS + ".mreplay_clip", "best") is True
        assert _mr(w)["clip"]["part"] == [0, 4000] and _mr(w)["clip"]["state"] == "replay"
        _wait(w, lambda: _mr(w)["clip"]["state"] == "done")
        assert seen["clip"]["state"] == "draw" and seen["clip"]["at_ms"] == 2000
        assert seen["clip"]["pic"].endswith("000001.jpg")
        clip = _mr(w)["clip"]
        assert clip["path"].endswith("a.mp4") and clip["ver"] and not os.path.exists(seen["preview"])
    with web_app(tmp_path / "two", mfr="stern") as w:
        os.makedirs(tmp_path / "2")
        _card(w, tmp_path / "2", monkeypatch, secs=1.0)
        w.answers[:] = [str(tmp_path / "b.mp4")]
        assert w.call(NS + ".mreplay_clip", "game") is True
        assert w.call(NS + ".mreplay_clip_stop") is True
        clip = _mr(w)["clip"]
        assert clip["state"] == "" or (clip["stopping"] and clip["speed"] == 0.0 and not clip["rec"])
        _wait(w, lambda: _mr(w)["clip"]["state"] == "")
        clip = _mr(w)["clip"]
        assert clip["part"] is None and clip["pic"] == "" and not clip["stopping"]


# ---- the recorder ------------------------------------------------------------------------------
def test_the_live_picture_is_one_whole_file_a_few_times_a_second():
    args, graph = clipcap.eye_output("/spool", clipcap.EYE_FPS / 4.0)
    assert args[-1].replace("\\", "/") == "/spool/clip_live.jpg" and "-update" in args and "-atomic_writing" in args
    assert graph % "vflip," == "fps=1.25,vflip,scale=480:-2:flags=area"     # 5 a second when the game runs 4 times as fast


def test_the_picture_on_the_way_comes_from_the_renderers_small_one(tmp_path):
    ring, out = tmp_path / "ring", tmp_path / "out"
    ring.mkdir()
    out.mkdir()
    (ring / "glthumb.png").write_bytes(b"an earlier run's")
    eye = clipcap.RingEye(str(ring), str(out))
    eye.tick()
    assert (ring / "glthumb.req").exists() and not (out / "clip_live.png").exists()
    (ring / "glthumb.png").write_bytes(b"new")
    os.utime(ring / "glthumb.png", (time.time() + 5,) * 2)
    eye.next = 0
    eye.tick()
    assert (out / "clip_live.png").read_bytes() == b"new"
    eye.recording()
    assert not (ring / "glthumb.req").exists()
    eye.stop()


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bash"), reason="the relay runs on the rig's Linux")
def test_the_relay_carries_the_state_and_the_newest_picture(tmp_path):
    rig, app = tmp_path / "rig", tmp_path / "app"
    rig.mkdir()
    app.mkdir()
    (app / "ctl").write_text("stop\n")
    (rig / "state").write_text("{}")
    (rig / "clip_live.png").write_bytes(b"way")
    life = subprocess.Popen(["sleep", "30"])
    relay = subprocess.Popen(["bash", os.path.join(RIG, "cliprelay.sh"), str(life.pid), str(app / "ctl"), str(rig / "ctl"),
                              str(rig / "state"), str(app / "state.json")])

    def until(cond):
        end = time.time() + 10
        while not cond():
            assert time.time() < end
            time.sleep(0.05)
    try:
        until(lambda: (app / "clip_live.png").exists() and (app / "state.json").exists() and (rig / "ctl").exists())
        assert (rig / "ctl").read_text() == "stop\n"
        (rig / "clip_live.jpg").write_bytes(b"film")
        os.utime(rig / "clip_live.jpg", (time.time() + 5,) * 2)
        until(lambda: (app / "clip_live.jpg").exists() and (app / "clip_live.jpg").read_bytes() == b"film")
    finally:
        life.kill()
        life.wait()
        assert relay.wait(10) is not None


# ---- the drawing's own picture -------------------------------------------------------------------
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_drawing_keeps_a_small_picture_a_second_and_the_same_video(tmp_path):
    folder = str(tmp_path / "s")
    _spool(tmp_path / "s", secs=3)
    looks = str(tmp_path / "looks")
    os.makedirs(looks)
    plain, seen = str(tmp_path / "plain.mp4"), str(tmp_path / "seen.mp4")
    GC.compose(folder, _game(TWO), plain, "x")
    GC.compose(folder, _game(TWO), seen, "x", preview=looks)

    def frames(p):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-map", "0:v", "-f", "framemd5", "-"], check=True,
                              capture_output=True).stdout
    assert frames(plain) == frames(seen)
    pics = sorted(os.listdir(looks))
    assert pics and pics[0] == "000001.jpg"
    with open(os.path.join(looks, pics[0]), "rb") as f:
        assert f.read(2) == b"\xff\xd8"


# ---- the page ------------------------------------------------------------------------------------
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_line_never_runs_back_and_catches_up_within_a_second():
    src = open(FILM_JS, encoding="utf-8").read()
    fn = src[src.index("export function follow("):]
    fn = fn[:fn.index("\n}\n") + 2].replace("export ", "")
    got = subprocess.run(["node", "-e", fn + """
      const run = (k, off) => { let at = 0, back = 0; for (let t = 0; t < 1000; t += 16) {
        const to = follow(at, off + k * t, k, 16); if (to < at) back++; at = to; } return [Math.abs(at - (off + k * 992)), back]; };
      console.log(JSON.stringify([run(1, 800), run(4, 2000), run(1, -300), follow(null, 7, 1, 16)]));"""],
                         capture_output=True, text=True, check=True).stdout
    (one, b1), (four, b4), (ahead, b0), first = json.loads(got)
    assert one < 60 and four < 200 and ahead < 60 and not (b1 or b4 or b0) and first == 7


# ---- what a replay feeds of the lead before the game's start (swreplay.py, s3replay.py) ---------------------------
NAMES = """# godzilla_pro switch list
25 1009 0 8 Service Select
33 1025 0 23 Coin Door Power Interlock
34 70 1 2 Action Button
36 73 1 11 Start Button
39 76 1 16 Left Coin
59 10 8 24 Right Flipper Button
65 12 8 31 Right Flipper EOS
"""
LEAD = """[trace] 20000 ms game 2 start at 1796176494 - godzilla_pro 1.17, switches 1..98
[swstate] 20000 ms closed 33,34,66
[swmap] 20000 ms 25:0.8,33:0.23,34:1.2,36:1.11,39:1.16,59:8.24,65:8.31,66:8.32
[sw] 9000 ms +25h
[sw] 9100 ms -25h
[sw] 10000 ms +39h
[sw] 10100 ms -39h
[sw] 11000 ms +33h
[sw] 15000 ms +36h
[sw] 15100 ms -36h
[sw] 16000 ms +59h +65h
[sw] 16100 ms -59h -65h
[sw] 19950 ms +34h
[sw] 21000 ms -66h
"""


def _feeder(name):
    for d in ("spike2_emu", "spike3_emu"):
        if os.path.join(ROOT, "tools", d) not in sys.path:
            sys.path.append(os.path.join(ROOT, "tools", d))
    return __import__(name)


def _fed(out):
    return [ln.split()[0] + " " + ln.split()[-1 if "sw" in ln else 1] for ln in out.splitlines() if ln[:1].isdigit()]


@pytest.mark.parametrize("feeder", ["swreplay", "s3replay"])
@pytest.mark.parametrize("before, want", [
    ("", ["10000 +39", "10100 -39", "15000 +36", "15100 -36", "16000 +59", "16100 -59", "19950 +34", "21000 -66"]),
    # the game before ended at 15500: its Start and flippers are not this game's, a coin is a credit all the same
    ("[before] 15500 ms the game before ended\n",
     ["10000 +39", "10100 -39", "16000 +59", "16100 -59", "19950 +34", "21000 -66"]),
])
def test_early_coins_and_the_start_menu_are_fed(tmp_path, capsys, feeder, before, want):
    names = NAMES
    if feeder == "s3replay":                            # the rig's table counts its switches another way than the record
        names = "".join("%d %s" % (i, ln.split(None, 1)[1]) for i, ln in enumerate(NAMES.splitlines(True)[1:], 33))
    (tmp_path / "names").write_text(names)
    (tmp_path / "switches.log").write_text(before + LEAD)
    args = [str(tmp_path / "switches.log"), "--dry", "--names", str(tmp_path / "names")]
    assert _feeder(feeder).main(args + (["--machine"] if feeder == "swreplay" else [])) == 0
    out = capsys.readouterr().out
    fed = _fed(out)
    assert fed[6:] == want
    # one player: a credit's four quarters less the one in the record, done before the record's first change
    assert fed[:6] == ["7500 +39", "7650 -39", "8000 +39", "8150 -39", "8500 +39", "8650 -39"]
    assert "closed at the start: 33,66" in out          # the door, moved and not fed: as it stood at the start


def test_the_coins_are_for_the_players_who_played(tmp_path):
    """Credit to spare would let a Start the machine took no notice of add a player."""
    S = _feeder("swreplay")
    names = {36: "Start Button", 40: "Center Coin", 39: "Left Coin", 33: "Coin Door Power Interlock"}
    start = [(10000, 36, True), (10100, 36, False)]
    assert [e[1:] for e in S.missing_coins(start, names, 1, 10000)] == [(39, True), (39, False)] * 4
    assert len(S.missing_coins(start, names, 2, 10000)) == 16
    paid = [(t, 40, on) for t in (1000, 2000, 3000, 4000) for on in (True, False)]
    assert S.missing_coins(paid + start, names, 1, 10000) == [] and S.missing_coins(start, {36: "Start Button"}, 1, 10000) == []
    assert {e[1] for e in S.missing_coins(paid[:4] + start, names, 1, 10000)} == {40}
    later = [(t + 20000, sw, on) for t, sw, on in paid]          # paid in after the start: no help to it
    assert len(S.missing_coins(start + later, names, 1, 10000)) == 8
    log = tmp_path / "switches.log"
    for line, n in (("ball_end 1 player 2 scores 5 0 0 0", 2), ("game 1 over scores 5 6 7 0", 3),
                    ("ball_end 1 player 1 scores 5 0 0 0", 1)):
        log.write_text("[trace] 2000 ms %s\n" % line)
        assert S.players_of(str(log)) == n


def test_presses_before_an_operators_are_not_fed():
    S = _feeder("swreplay")
    names = {25: "Service Select", 36: "Start Button", 39: "Left Coin"}
    lead = [(1, 39, True), (2, 39, False), (3, 25, True), (4, 25, False)]
    assert S.early_lead(lead, names) == []
    assert S.early_lead(lead + [(5, 36, True), (6, 36, False)], names) == [4, 5]
    assert S.early_lead(lead, {}) == []                 # a rig without the names: as before


def test_a_record_says_when_the_game_before_ended():
    from pinball_decryptor.core import machine_replay as MR
    a = LEAD.replace("game 2", "game 1").replace("20000 ms", "2000 ms").split("[sw]")[0]
    gs = MR.games_in(a + "[sw] 2100 ms -66h\n[trace] 15500 ms game 1 over scores 10 0 0 0\n" + LEAD)
    assert gs[1].lines[0].startswith("[before] 15500 ms") and not gs[0].lines[0].startswith("[before]")
