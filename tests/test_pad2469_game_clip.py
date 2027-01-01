"""PAD-2469: a recorded game, or a stretch of it, as one video (core/game_clip.py, tools/spike2_emu/clipcap.py,
webui/emulate_clip.py)."""
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import wave

import pytest

from pinball_decryptor.core import game_clip as GC, machine_replay as MR
from tests.test_machine_replay import _zip
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
import clipcap  # noqa: E402

NS = "emulate"
START = "[trace] 10000 ms game 1 start at 1796176000 - godzilla_le 1.16, switches 1..98\n[swstate] 10000 ms closed 33\n"
TWO = START + """[sw] 11000 ms +40h
[trace] 40000 ms ball_end 1 player 1 scores 1000 0 0 0
[trace] 40010 ms ball_end 1 player 1 scores 1000 0 0 0
[trace] 70000 ms ball_end 1 player 2 scores 1000 9000 0 0
[trace] 100000 ms ball_end 2 player 1 scores 8000 9000 0 0
[trace] 130000 ms ball_end 2 player 2 scores 8000 9500 0 0
[trace] 131000 ms game 1 over scores 8000 11500 0 0
"""
CUT = START + "[trace] 40000 ms ball_end 1 player 1 scores 5000 0 0 0\n[sw] 90000 ms +40h\n"
NIL = START + "[trace] 40000 ms ball_end 1 player 1 scores 0 0 0 0\n[trace] 41000 ms game 1 over scores 0 0 0 0\n"


def _game(text):
    return MR.games_in(text)[0]


# ---- which stretch ---------------------------------------------------------------------------
def test_best_ball_comes_first_and_a_ball_said_twice_is_one():
    cuts = GC.cuts(_game(TWO))
    assert [c.kind for c in cuts] == ["best", "game", "ball", "ball", "ball", "ball"]
    assert (cuts[0].player, cuts[0].ball, cuts[0].points) == (2, 1, 9000)
    assert (cuts[0].start_ms, cuts[0].end_ms) == (40000, 70000)
    assert [(c.player, c.ball, c.points) for c in cuts[2:]] == [(1, 1, 1000), (2, 1, 9000), (1, 2, 7000), (2, 2, 2500)]
    assert len({c.key for c in cuts}) == len(cuts)


def test_a_game_cut_short_offers_its_last_ball_without_points():
    cuts = GC.cuts(_game(CUT))
    assert cuts[0].kind == "best" and cuts[0].points == 5000
    assert cuts[-1].ball == 2 and cuts[-1].points is None and cuts[-1].end_ms == 90000


def test_a_game_without_a_score_has_no_best_ball():
    assert [c.kind for c in GC.cuts(_game(NIL))] == ["game", "ball"]


def test_a_part_is_held_to_the_game():
    g = _game(TWO)
    c = GC.part(g, 10, 500)
    assert (c.start_ms, c.end_ms) == (20000, g.end_ms)
    for a, b in ((10, 11), (50, 20), (900, 990)):
        with pytest.raises(GC.ClipError):
            GC.part(g, a, b)


# ---- the score -------------------------------------------------------------------------------
def test_the_board_says_who_is_up_and_keeps_a_ball_until_its_bonus_is_in():
    b = GC.board_from_lines(_game(TWO))
    assert b.players == 2
    assert b.at(20000) == (1, 1, 0)
    assert b.at(41000)[:2] == (1, 1)                 # still ball 1 while its bonus counts
    assert b.at(60000) == (2, 1, 0)
    assert b.at(90000) == (1, 2, 1000)
    assert b.at(200000) == (2, 2, 11500)             # the game is over: no ball 3


def test_a_replay_that_scored_another_way_is_said(tmp_path):
    g = _game(TWO)
    whole = GC.cuts(g)[1]
    assert GC.parted(str(tmp_path), g, whole) is None
    (tmp_path / "clip_trace.txt").write_text(TWO.replace("8000 9000", "7000 9000"))
    assert GC.parted(str(tmp_path), g, whole) == (2, 8000, 7000)
    assert GC.parted(str(tmp_path), g, GC.cuts(g)[0]) is None        # it parted after this ball


def test_the_warning_names_the_players_own_ball(tmp_path):
    """A machine that has played for years counts its balls on from game to game."""
    text = START + "".join("[trace] %d ms ball_end %d player 1 scores %d 0 0 0\n" % (30000 * i, 20 + i, 1000 * i)
                           for i in (1, 2, 3)) + "[trace] 91000 ms game 1 over scores 3000 0 0 0\n"
    g = _game(text)
    (tmp_path / "pad_input_trace").write_text(text.replace("22 player 1 scores 2000", "22 player 1 scores 1500"))
    assert GC.parted(str(tmp_path), g, GC.cuts(g)[1]) == (2, 2000, 1500)


def test_a_replay_that_never_started_the_game_makes_no_video(tmp_path):
    (tmp_path / "pad_input_trace").write_text("[sw] 50 ms -9h\n")
    with pytest.raises(GC.ClipError, match="did not start"):
        GC.board_of(str(tmp_path), _game(TWO))


def test_a_bonus_noted_late_is_shown_when_it_was_counted():
    ends = [(10000, 1), (20000, 2)]
    late = [(5000, 1, 100), (10000, 1, 100), (18000, 2, 50), (22000, 2, 70), (60000, 1, 900), (61000, 1, 950)]
    assert GC._bonus_when_counted(late, ends) == [
        (5000, 1, 100), (10000, 1, 100), (16000, 1, 900), (18000, 2, 50), (22000, 2, 70), (61000, 1, 950)]


# ---- what the rig keeps ----------------------------------------------------------------------
def test_sound_sits_where_it_was_played():
    rate, ch = 1000, 1
    pcm = b"".join(struct.pack("<h", i % 30000) for i in range(10000))
    ticks = [(100 + i * 0.25, int(i * 0.25 * rate) * 2) for i in range(41)]
    out = clipcap.lay_sound(ticks, 102.0, 3.0, rate, ch, lambda a, b: pcm[a:b])
    got = struct.unpack("<3000h", out)
    assert abs(got[0] - 2000) <= 1 and got[2999] - got[0] == 2999


def test_sound_after_a_gap_is_placed_anew():
    rate = 1000
    pcm = b"".join(struct.pack("<h", 1 + i % 30000) for i in range(4000))
    ticks = [(i * 0.25, int(min(i, 8) * 0.25 * rate) * 2) for i in range(17)]          # 2 s played, then quiet
    ticks += [(4.0 + i * 0.25, 4000 + int(i * 0.25 * rate) * 2) for i in range(1, 9)]   # then 2 s more
    got = struct.unpack("<6000h", clipcap.lay_sound(ticks, 0.0, 6.0, rate, 1, lambda a, b: pcm[a:b]))
    assert got[1000] and not got[3000] and got[5000]
    assert abs(got[5000] - 3000) <= 300


def test_a_game_that_never_said_its_sound_leaves_a_silent_video(tmp_path):
    raw = tmp_path / "a.raw"
    s = clipcap.PcmSound(str(raw), str(tmp_path / "missing.fmt"))
    for i in range(4):
        raw.write_bytes(b"\1\0" * 100 * (i + 1))
        s.tick(10.0 + i)
    assert s.save(10.0, 3.0, str(tmp_path / "o.wav")) is False


def test_the_sound_card_the_game_plays_on_is_the_one_kept(tmp_path):
    s = clipcap.PcmSound(str(tmp_path / "card*.raw"), "100 1")
    for i in range(1, 9):
        (tmp_path / "card0.raw").write_bytes(b"\0\0" * 100)
        (tmp_path / "card1.raw").write_bytes(b"\1\1" * 100 * i)
        s.tick(10.0 + i)
    assert s.save(12.0, 3.0, str(tmp_path / "o.wav"))
    with wave.open(str(tmp_path / "o.wav")) as w:
        assert set(w.readframes(300)) == {1}


def test_held_switches_are_worked_out_for_an_emulator_game():
    lines = ["[trace] 100 ms game 1 start at 0 - x 1.0, switches 1..98", "[swstate] 100 ms closed ",
             "[sw] 50 ms -9h", "[sw] 150 ms -36h", "[sw] 160 ms +40h", "[sw] 170 ms -40h", "[sw] 180 ms -66h"]
    assert MR.with_held_switches(lines)[1] == "[swstate] 100 ms closed 36,66"
    whole = ["[swstate] 100 ms closed 33,36", "[sw] 150 ms -36h"]
    assert MR.with_held_switches(whole) == whole
    assert MR.with_held_switches(["[sw] 1 ms -3h"]) == ["[sw] 1 ms -3h"]


# ---- the picture -----------------------------------------------------------------------------
def _spool(folder, secs=2, lamps=True, sound=True):
    folder.mkdir()
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0x2060c0:s=320x180:r=30:d=%d" % secs, str(folder / "clip_screen.mkv")], check=True)
    if sound:
        with wave.open(str(folder / "clip_sound.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"".join(struct.pack("<h", (i * 700) % 9000) for i in range(8000 * secs)))
    if lamps:
        (folder / "clip_lamps.json").write_text(json.dumps(dict(lamps=[[20, 40], [60, 160]], base=[80, 200], radius=5,
                                                                glow=10)))
        with open(folder / "clip_lamps.bin", "wb") as f:
            f.write(struct.pack("<f", 0.0) + bytes((255, 0, 0, 255, 40)) + bytes(5))
            f.write(struct.pack("<f", 1.0) + bytes(5) + bytes((0, 255, 0, 255, 40)))
    (folder / "clip.json").write_text(json.dumps(dict(ok=True, fps=30, w=320, h=180, secs=secs, sound=sound,
                                                      marks=[[0.0, 40000], [secs, 40000 + secs * 1000]])))


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_a_capture_becomes_a_video_with_picture_and_sound(tmp_path):
    pytest.importorskip("PIL")
    _spool(tmp_path / "s")
    out = tmp_path / "v.mp4"
    said = []
    made = GC.compose(str(tmp_path / "s"), _game(TWO), str(out), "Godzilla LE", progress=said.append)
    assert made == {"seconds": 2.0, "sound": True, "lights": True} and said[-1] == 1.0
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)],
                                     capture_output=True, check=True).stdout)["streams"]
    assert {s["codec_type"]: s["codec_name"] for s in info} == {"video": "h264", "audio": "aac"}
    assert (info[0]["width"], info[0]["height"]) == (1920, 1080)

    def at(t):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f",
                              "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        _s, (x, y, w, h), _b = GC.layout((320, 180), (80, 200))
        def px(i):
            lx, ly = ((20, 40), (60, 160))[i]
            o = (int(y + ly * h / 200) * 1920 + int(x + lx * w / 80)) * 3
            return raw[o:o + 3]
        return px(0), px(1)
    red, off = at(0.5)
    assert red[0] > 200 and red[1] < 90 and max(off) < 60
    off, green = at(1.5)
    assert green[1] > 200 and max(off) < 60


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_a_picture_with_frames_missing_still_lasts_as_long_as_its_sound(tmp_path):
    """PAD-2376: a busy PC takes fewer frames, each at its own time, and the last one before the end."""
    pytest.importorskip("PIL")
    _spool(tmp_path / "s", secs=3)
    screen = tmp_path / "s" / "clip_screen.mkv"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",         # black, white from 1 s
                    "color=c=black:s=320x180:r=30:d=2,drawbox=c=white:t=fill:enable='gte(t,1)',"
                    "select='not(mod(n,10))'", "-fps_mode", "vfr", str(screen)], check=True)
    out = tmp_path / "v.mp4"
    GC.compose(str(tmp_path / "s"), _game(TWO), str(out), "Godzilla LE")
    n = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-count_packets", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", str(out)], capture_output=True, check=True).stdout
    assert int(n.strip().strip(b",")) == 90
    (x, y, w, h) = GC.layout((320, 180), (80, 200))[0]
    for t, lit in ((0.8, False), (1.2, True), (2.8, True)):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f",
                              "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        assert (raw[((y + h // 2) * 1920 + x + w // 2) * 3] > 128) == lit, t


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_stopping_leaves_no_video(tmp_path):
    pytest.importorskip("PIL")
    _spool(tmp_path / "s", lamps=False, sound=False)
    out = tmp_path / "v.mp4"
    out.write_bytes(b"kept")
    with pytest.raises(GC.Cancelled):
        GC.compose(str(tmp_path / "s"), _game(TWO), str(out), "x", cancel=lambda: True)
    assert out.read_bytes() == b"kept" and sorted(os.listdir(tmp_path)) == ["s", "v.mp4"]


def test_a_replay_that_kept_nothing_says_so(tmp_path):
    with pytest.raises(GC.ClipError, match="before the part to record"):
        GC.read_spool(str(tmp_path))
    (tmp_path / "clip.json").write_text('{"ok": false, "why": "the game stopped"}')
    with pytest.raises(GC.ClipError, match="the game stopped"):
        GC.read_spool(str(tmp_path))


# ---- the card --------------------------------------------------------------------------------
def _wait(w, cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(0.02)
    raise AssertionError("condition never came true")


def _mr(w):
    return w.state(NS).get("mreplay") or {}


def _card(w, tmp_path, monkeypatch, rc=0, secs=0.3):
    """The Stern card with the test zip's first game picked and a stand-in rig; the commands it ran."""
    path, card = _zip(tmp_path)
    svc, cmds = w.window.service(NS), []
    monkeypatch.setattr("pinball_decryptor.webui.emulate_replay.replay_dir", lambda: str(tmp_path / "replays"))

    def popen(cmd, **kw):
        cmds.append([str(c) for c in cmd])
        return subprocess.Popen([sys.executable, "-c", "import time, sys; print('[replay 2 ms] handing the game the "
                                 "record', flush=True); time.sleep(%r); sys.exit(%d)" % (secs, rc)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    monkeypatch.setattr(svc, "_popen", popen)
    w.answers[:] = [path]
    w.call(NS + ".mreplay_pick")
    _wait(w, lambda: _mr(w)["card"] == card)
    w.call(NS + ".mreplay_select", 0)
    return cmds


def test_the_card_saves_the_best_ball(tmp_path, monkeypatch):
    drawn = []

    def compose(folder, game, out, title, cancel=None, progress=None, preview=""):
        drawn.append((folder, title))
        with open(out, "wb") as f:
            f.write(b"video")
        return dict(seconds=4.0, sound=False, lights=True)
    monkeypatch.setattr(GC, "compose", compose)
    with web_app(tmp_path, mfr="stern") as w:
        cmds = _card(w, tmp_path, monkeypatch)
        clip = _mr(w)["clip"]
        assert clip["cuts"][0]["key"] == "best"
        assert clip["cuts"][0]["label"] == "Best ball (ball 1): 0:04, 2,000 points"
        out = tmp_path / "Godzilla.mp4"
        w.answers[:] = [str(out)]
        assert w.call(NS + ".mreplay_clip", "best") is True
        _wait(w, lambda: _mr(w)["clip"]["state"] == "done")
        assert "--show" not in cmds[0] and cmds[0][cmds[0].index("--clip") + 1] == "1000:5000"
        clip = _mr(w)["clip"]
        assert clip["path"] == str(out) and "no sound" in clip["warn"] and out.read_bytes() == b"video"
        assert drawn[0][1] == "Godzilla LE" and _mr(w)["report"] is None and _mr(w)["run"] is None
        # a plain replay afterwards is a plain replay again
        assert w.call(NS + ".mreplay_start") is True
        assert "--show" in cmds[1] and "--clip" not in cmds[1]


def test_a_part_with_bad_times_starts_nothing(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        cmds = _card(w, tmp_path, monkeypatch)
        assert w.call(NS + ".mreplay_clip", "part", "x", "0:07") is False
        assert "like 1:30" in _mr(w)["clip"]["line"]
        assert w.call(NS + ".mreplay_clip", "part", "0:07", "0:08") is False
        assert "at least 3 seconds" in _mr(w)["clip"]["line"] and not cmds


def test_stop_and_a_failed_replay_say_so(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        _card(w, tmp_path, monkeypatch, rc=1, secs=1.0)
        w.answers[:] = [str(tmp_path / "a.mp4")]
        assert w.call(NS + ".mreplay_clip", "game") is True
        assert w.call(NS + ".mreplay_start") is False                 # one at a time
        _wait(w, lambda: _mr(w)["clip"]["state"] == "failed")
        assert "ended early" in _mr(w)["clip"]["line"]
        w.answers[:] = [str(tmp_path / "a.mp4")]
        assert w.call(NS + ".mreplay_clip", "game") is True
        assert w.call(NS + ".mreplay_clip_stop") is True
        _wait(w, lambda: _mr(w)["clip"]["state"] == "")
        assert _mr(w)["clip"]["line"] == "Stopped. No video was saved." and not (tmp_path / "a.mp4").exists()


def test_times_are_read_as_people_type_them():
    from pinball_decryptor.webui.emulate_clip import file_name, seconds_of
    assert [seconds_of(t) for t in ("1:30", "90", "1:02:03", " 0:05 ", "", "a:1", None)] == [
        90, 90, 3723, 5, None, None, None]
    assert file_name("AC/DC: Pro", GC.Cut("best", 0, 9000, 2)) == "AC DC Pro best ball.mp4"


def test_a_jersey_jack_replays_live_score_lines_move_the_score_between_the_ball_ends():
    lines = ["[trace] 1000 ms game 1 start at 5 - Wonka 03.03, switches 0..296",
             "[score] 3000 ms player 1 250", "[score] 4500 ms player 1 900",
             "[trace] 9000 ms ball_end 1 player 1 scores 950 0 0 0"]
    b = GC.board_from_lines(type("G", (), {"lines": lines, "complete": True, "players": 1, "scores": (950, 0, 0, 0)})(), clock=lambda ms: ms + 100)
    seen = [(t, v) for t, _p, v in b.scores]
    assert (3100, 250) in seen and (4600, 900) in seen


def test_a_jersey_jack_clip_makes_the_sounds_pipe_before_the_game_and_ends_the_reader():
    emu = os.path.join(ROOT, "tools", "jjp_emu")
    sh = open(os.path.join(emu, "jjpreplayrun.sh"), encoding="utf-8").read()
    assert sh.index("JJP_AUDIO_KEEP=$SPOOL/sound") < sh.index("clipcap.py\" --out")
    assert sh.index('. "$HERE/padpath.sh"') < sh.index("JAIL=${JJP_JAIL")      # its own rig's, not rig 0's
    assert "pkill -f \"jjpaudiocap.py --fifo $JAIL/" in sh[sh.index("put_back() {"):]
    au = open(os.path.join(emu, "audio.sh"), encoding="utf-8").read()
    assert '[ -p "$FIFO" ] && break' in au
    assert "JJP_TRACE_SCORES=1" in open(os.path.join(emu, "run_game.sh"), encoding="utf-8").read()


# ---------------------------------------------------------------------------------------------- Spooky
SPK = os.path.join(ROOT, "tools", "spooky_emu")


def _read(*parts):
    with open(os.path.join(SPK, *parts), encoding="utf-8") as f:
        return f.read()


def _module(name, folder=SPK):
    spec = importlib.util.spec_from_file_location("pad2469_" + name, os.path.join(folder, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_last_ball_stays_up_when_the_game_never_noted_its_end(tmp_path):
    lines = ["[trace] 1000 ms game 1 start at 5 - looney 2025.10.08, switches 0..127, spooky godot"]
    lines += ["[trace] %d ms ball_end %d player 1 scores %d 0 0 0" % (n * 20000, n, n * 100) for n in (1, 2, 3)]
    (tmp_path / "pad_input_trace").write_text("\n".join(lines) + "\n")
    b = GC.board_of(str(tmp_path), MR.games_in("\n".join(lines))[0])
    assert b.at(30000)[1] == 2 and b.at(55000)[1] == 3
    assert b.at(90000)[1] == 3                       # there was no ball 4


def test_a_spooky_boards_lights_are_read_from_the_rigs_state(tmp_path):
    L = _module("spkcliplamps")
    rgb = bytearray(L.SLOTS * 3)
    rgb[3:6] = bytes((0, 128, 0))
    (tmp_path / "vpxhw.state").write_bytes(bytes(L.HEAD + L.SLOTS) + bytes(rgb))
    lamps = L.Lamps(L.Warden(str(tmp_path)))
    now = lamps.tick()
    assert len(now) == len(lamps.layout()["names"]) == L.SLOTS and lamps.layout()["lamps"] == []
    assert now[0] == L.DARK and now[1][:3] == (0, 255, 0) and 0.6 < now[1][3] < 0.7
    (tmp_path / "vpxhw.state").write_bytes(b"half")   # caught half written: the last whole one stands
    assert lamps.tick() == now


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_only_the_lights_that_lit_are_shown_when_nothing_says_where_they_sit(tmp_path):
    spool = tmp_path / "s"
    _spool(spool)
    (spool / "clip_lamps.json").write_text(json.dumps(dict(lamps=[], base=[0, 0], radius=5, glow=10, names=list("abc"))))
    with open(spool / "clip_lamps.bin", "wb") as f:
        f.write(struct.pack("<f", 0.0) + bytes(5) + bytes((255, 0, 0, 255, 40)) + bytes(5))
        f.write(struct.pack("<f", 1.0) + bytes(15))
    assert GC.read_spool(str(spool)).states.shape[1] == 1
    (spool / "clip_lamps.bin").write_bytes(struct.pack("<f", 0.0) + bytes(15))
    assert GC.read_spool(str(spool)).states is None


def test_a_spooky_sound_without_a_header_is_read_as_its_game_says(tmp_path):
    A = _module("jjpaudiocap", os.path.join(ROOT, "tools", "jjp_emu"))
    (tmp_path / "mixer").write_text("48000 1")
    assert A.raw_format(str(tmp_path / "mixer")) == (1, 1, 48000, 16)


def test_a_spooky_clip_keeps_sound_score_and_lights_and_leaves_nothing_behind():
    sh = _read("spkreplayrun.sh")
    assert sh.index("export SPK_CLIP=$SPOOL") < sh.index("watch.sh\" \"$UPD") < sh.index('clipcap.py" --out')
    finish = sh[sh.index("finish() {"):sh.index("trap 'finish")]
    assert "jjpaudiocap.py --fifo $RIG/" in finish and 'rm -rf "$SPOOL"' in finish
    assert "PAD_TRACE_SCORES=1" in _read("clipsound.sh")
    assert "PAD_TRACE_SCORES" in _read("proc", "netns.sh")            # that rig builds the game's environment anew
    for rel in (("modes", "godot", "pad_modes.gd"), ("modes", "proc", "padmodes_proc.py"), ("modes", "unity", "PadModes.cs")):
        text = _read(*rel)
        assert "PAD_TRACE_SCORES" in text and "[score] " in text, rel
    for rel in (("run_game.sh",), ("proc", "run_game.sh")):
        assert "SPK_CLIP" in _read(*rel) and "clip_sound " in _read(*rel)


def test_every_makers_rig_asks_the_game_for_the_score_when_a_video_is_made():
    for maker in ("pb_emu", "pbio_emu", "ap_emu"):                    # their sound settings do not carry CLIP_ENV
        with open(os.path.join(ROOT, "tools", maker, "run_game.sh"), encoding="utf-8") as f:
            line = [x for x in f if "PAD_TRACE_SCORES=1" in x and "PAD_CLIP" in x]
        assert len(line) == 1, maker
    for maker in ("bof_emu", "dp_emu"):
        with open(os.path.join(ROOT, "tools", maker, "run_game.sh"), encoding="utf-8") as f:
            assert "$CLIP_ENV" in f.read(), maker


def test_the_video_calls_every_makers_game_by_its_name():
    from types import SimpleNamespace as G
    from pinball_decryptor.webui.emulate_jjp_replay import JJPReplayMixin
    from pinball_decryptor.webui.emulate_replay import MachineReplayMixin, SpookyMachineReplayMixin
    assert MachineReplayMixin._clip_name(G(title="godzilla_le")) == "Godzilla LE"
    assert JJPReplayMixin._clip_name(G(title="GunsNRoses")) == "Guns N' Roses"
    assert SpookyMachineReplayMixin._clip_name(G(title="bj")) == "Beetlejuice"
    assert SpookyMachineReplayMixin._clip_name(G(title="ac")) == "Alice Cooper's Nightmare Castle"


def test_the_score_follows_a_record_that_waited_for_the_replayed_game():
    """A replayed Dune took its first ball 8 s late: from there on its score is that much later than the record's."""
    head = "[trace] %d ms game 1 start at 5 - dune 2026.11.10, switches 0..127, bof godot"
    rec = MR.games_in("\n".join([head % 1000, "[sw] 1100 ms -14h", "[sw] 1400 ms -77h +79h", "[sw] 9000 ms -79h",
                                 "[sw] 12000 ms +61h", "[sw] 12100 ms -61h"]))[0]
    lines = [head % 50000, "[sw] 58100 ms -14h", "[score] 58200 ms player 1 10", "[sw] 58400 ms -77h +79h",
             "[sw] 66000 ms -79h", "[sw] 69000 ms +61h", "[score] 69050 ms player 1 500", "[sw] 69100 ms -61h"]
    played = MR.games_in("\n".join(lines))[0]
    clock = GC.record_clock(played, rec)
    assert [clock(ms) for ms in (50000, 58100, 66000, 69050, 70000)] == [1000, 1100, 9000, 12050, 13000]
    assert clock(57000) <= 1100                      # never past the change it waited for
    b = GC.board_from_lines(played, clock)
    assert b.at(12000)[2] == 10 and b.at(12060)[2] == 500


def test_a_replay_that_never_waited_keeps_its_start_as_the_clock():
    head = "[trace] %d ms game 1 start at 5 - dune 2026.11.10, switches 0..127, bof godot"
    rec, played = (MR.games_in(head % ms)[0] for ms in (1000, 7000))
    assert GC.record_clock(played, rec)(9500) == 3500
