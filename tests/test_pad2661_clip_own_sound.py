"""PAD-2661 (Franken Pinball): a replacement clip's own sound takes the place of the sound the game
plays with that clip: which sound (core.clip_track), and the Video tab keeping the Audio tab in step
(webui.clip_own_sound)."""
import hashlib
import json
import math
import os
import struct
import subprocess
import time
import wave

import pytest

from pinball_decryptor.core import clip_track as CT
from pinball_decryptor.core.audio import _CREATE_FLAGS, find_ffmpeg
from pinball_decryptor.plugins.stern import clip_modes as CM
from pinball_decryptor.plugins.stern import clip_sounds as CS

FFMPEG = find_ffmpeg()
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")


# ---- which sound ---------------------------------------------------------------------------
def test_the_track_goes_on_the_first_sound_and_the_rest_of_the_scene_goes_silent():
    a, b, c = CT.Sound(["audio/a.wav"]), CT.Sound(["audio/b.wav", "audio/b2.wav"]), \
        CT.Sound(["audio/c.wav"], ["OtherClip"], "c")
    got = CT.plan([a, b, c], in_turn=True)
    assert (got.track, got.quiet, got.kept, got.why) == (["audio/a.wav"], ["audio/b.wav", "audio/b2.wav"], [c], "")
    # sounds that are not one after the other: only the first is the clip's for sure
    got = CT.plan([a, b], in_turn=False)
    assert (got.track, got.quiet) == (["audio/a.wav"], [])


def test_a_sound_other_clips_use_is_never_taken():
    assert CT.plan([CT.Sound(["audio/a.wav"], ["Other"]), CT.Sound(["audio/b.wav"])], True).why == "shared"
    assert CT.plan([CT.Sound([]), CT.Sound(["audio/b.wav"])], True).why == "nofile"
    assert CT.plan([], True).why == "unknown"


def test_the_sound_gets_the_clips_length():
    assert CT.fit(None, False, 9, 3) == (0.0, False, 1.0)
    assert CT.fit(None, True, 9, 3) == (3, False, 1.0)
    assert CT.fit("full", True, 9, 3) == (0.0, False, 1.0)
    assert CT.fit("loop", False, 2, 6) == (6, True, 1.0)
    assert CT.fit("stretch", False, 9, 3) == (3, False, 3.0)
    assert CT.fit(4.5, False, 9, 3) == (4.5, False, 1.0)
    assert CT.fit("stock", False, 9, 0) == (0.0, False, 1.0)        # the stock length is not known


def _clip(path, seconds=1.0, tone=None, late=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x48:r=10:d=%g" % seconds]
    if tone:
        cmd += ["-itsoffset", "%g" % late, "-f", "lavfi", "-i", "sine=f=%d:d=%g" % (tone, seconds - late)]
    cmd += ["-c:v", "mpeg4"] + (["-c:a", "aac"] if tone else []) + [str(path)]
    subprocess.run(cmd, check=True, creationflags=_CREATE_FLAGS)
    return path


def _samples(path):
    with wave.open(str(path), "rb") as w:
        n, ch, rate = w.getnframes(), w.getnchannels(), w.getframerate()
        data = struct.unpack("<%dh" % (n * ch), w.readframes(n))
    return data[::ch], rate


def _tone(path, start=0.0, end=None):
    """The pitch of *path* between two times, by its zero crossings (0 = silent)."""
    data, rate = _samples(path)
    data = data[int(start * rate):int(end * rate) if end else None]
    if not data or max(map(abs, data)) < 200:
        return 0
    ups = sum(1 for x, y in zip(data, data[1:]) if x < 0 <= y)
    return ups * rate / len(data)


@needs_ffmpeg
def test_the_track_starts_with_the_picture_and_keeps_its_pitch(tmp_path):
    src = _clip(tmp_path / "a.mov", 2.0, tone=500, late=0.5)
    out = CT.make_track(str(src), str(tmp_path / "o" / "a.wav"))
    assert _tone(out, 0.0, 0.4) == 0 and _tone(out, 0.7, 1.8) == pytest.approx(500, rel=.03)
    assert CT.wav_seconds(out) == pytest.approx(2.0, abs=.1)
    # at the stock clip's speed: twice as fast, the same pitch
    fast = CT.make_track(str(src), str(tmp_path / "o" / "b.wav"), (1.0, False, 2.0))
    assert CT.wav_seconds(fast) == pytest.approx(1.0, abs=.06)
    assert _tone(fast, 0.4, 0.9) == pytest.approx(500, rel=.05)
    loop = CT.make_track(str(src), str(tmp_path / "o" / "c.wav"), (5.0, True, 1.0))
    assert CT.wav_seconds(loop) == pytest.approx(5.0, abs=.05)
    assert _tone(loop, 2.8, 3.8) == pytest.approx(500, rel=.05)
    assert sorted(os.listdir(tmp_path / "o")) == ["a.wav", "b.wav", "c.wav"]        # no half-made files


@needs_ffmpeg
def test_a_clip_whose_sound_cannot_be_read_says_so(tmp_path):
    bad = tmp_path / "bad.mov"
    bad.write_bytes(b"no clip")
    with pytest.raises(CT.TrackError, match="bad.mov could not be read"):
        CT.make_track(str(bad), str(tmp_path / "x.wav"))
    assert os.listdir(tmp_path) == ["bad.mov"]


def test_silence_is_as_long_as_the_sound_it_replaces(tmp_path):
    path = CT.make_silence(str(tmp_path), 1.25)
    assert CT.wav_seconds(path) == pytest.approx(1.25) and not any(_samples(path)[0])
    # never longer than the sound, or the sound bank grows for a silence
    assert CT.wav_seconds(CT.make_silence(str(tmp_path), 1.5498)) == pytest.approx(1.54)
    assert CT.is_ours(path, str(tmp_path)) and not CT.is_ours(str(tmp_path / "a.wav"), str(tmp_path))


# ---- the Video tab --------------------------------------------------------------------------
SCENE, NEXT, SHARED, SHARED2, LOST = ("video/scene.mp4", "video/next.mp4", "video/shared.mp4",
                                      "video/shared2.mp4", "video/lost.mp4")
A = {n: "audio/idx%04d.wav" % n for n in (10, 11, 12, 13, 14)}


def _wav(path, hz, seconds=0.5):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / 44100)))
                               for i in range(int(44100 * seconds))))


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """A Stern project: scene.mp4 plays sounds 10, 11 and (with other clips) 12 one after the
    other; next.mp4 is followed by 13; two clips share 14; nothing is known of lost.mp4."""
    root = tmp_path / "proj"
    stock = _clip(tmp_path / "stock.mp4", 1.0).read_bytes()
    lines = []
    for rel in (SCENE, NEXT, SHARED, SHARED2, LOST):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(stock)
    for n, rel in A.items():
        _wav(root / rel, 100 + n)
    for rel in (SCENE, NEXT, SHARED, SHARED2, LOST) + tuple(A.values()):
        lines.append("%s\t%s\n" % (rel, hashlib.md5((root / rel).read_bytes()).hexdigest()))
    (root / ".checksums.md5").write_text("".join(lines), encoding="utf-8")
    card = tmp_path / "godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"
    card.write_bytes(b"\0" * 16)
    (root / ".extract_source.json").write_text(json.dumps(
        {"input_path": str(card), "input_name": card.name}), encoding="utf-8")
    CS.write_requests(str(root / CS.REQUESTS_TSV), [[]] * 10, {1: [10], 2: [11], 3: [12], 4: [13], 5: [14]}, {})
    sounds = CS.SoundReading(origin="port", count=10, calls=3, pairs={
        "scene": [[2, "record", 1, 0x12], [1, "record", 0, 0x10], [3, "record", 2, 0x14]],
        "next": [[4, "next", 4, 0x1000], [3, "name", -1, 0]],
        "shared": [[5, "next", 4, 0x2000]], "shared2": [[5, "next", 4, 0x3000]]})
    names = {rel: os.path.basename(rel)[:-4] for rel in (SCENE, NEXT, SHARED, SHARED2, LOST)}

    def fake(card_path, rows, cancel=None):
        return CM.CardClips(card=card_path, game="godzilla_pro", version="1.16.0", reading=CM.Reading(),
                            name_of=names, bank_of={n: ["/g/b", "2.asset/0.asset"] for n in names.values()},
                            sounds=sounds.to_json())
    monkeypatch.setattr(CM, "read_card", fake)
    return root


def _until(w, pred, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        got = pred()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("timed out: %r" % (w.state("video").get("preview") or {}).get("sounds"))


def _open(w, proj, listed=True):
    from tests.test_webui_video import _scan
    _scan(w, proj)
    _until(w, lambda: w.state("video")["modes"]["ready"])
    if listed:
        w.call("audio.scan")
        _until(w, lambda: w.state("audio").get("rows") and not w.state("audio").get("scanning"))


def _side(proj):
    p = proj / ".staged_changes.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _pick(w, rel, path):
    video = w.window._by_ns["video"]
    from pinball_decryptor.webui.video_undo import undoable
    w.run(lambda: undoable("the pick for %s")(lambda s: s._assign_path(rel, str(path)))(video))


def _clear(w, rel):
    w.call("video.select", rel)
    w.call("video.clear", [rel])


def _own(w, rel):
    w.call("video.select", rel)
    w.drain()
    return ((w.state("video").get("preview") or {}).get("sounds") or {}).get("own") or {}


def _kinds(proj):
    """{idx: the pitch of its replacement, 0 = silence} of the staged sounds."""
    return {int(rel[9:13]): round(_tone(p)) for rel, p in (_side(proj).get("audio") or {}).items()}


@needs_ffmpeg
@pytest.mark.parametrize("listed", [True, False], ids=["audio tab open", "audio tab never opened"])
def test_the_box_stages_the_clips_sound_and_undo_and_clear_take_it_back(tmp_path, proj, listed):
    from pinball_decryptor.webui import clip_own_sound as OS
    from tests.webui_harness import web_app
    mine = _clip(tmp_path / "mine" / "Mine.mov", 1.5, tone=700)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj, listed)
        assert w.state("video")["own_offer"] and not w.state("video")["own_sound"]       # off by default
        _pick(w, SCENE, mine)
        # with the box off the game's sound stays, and the notes offer the clip's
        own = _until(w, lambda: _own(w, SCENE) if _own(w, SCENE).get("text") else None)
        assert own["text"] == OS.HAS_TEXT and own["use"] == OS.USE_BUTTON and not own["choose"]
        assert not _side(proj).get("audio")
        w.call("video.set_own_sound", True)
        _until(w, lambda: len(_kinds(proj)) == 2)
        # the first sound plays the clip's, the second is silent, the one other clips use stays
        assert _kinds(proj) == {10: pytest.approx(700, abs=20), 11: 0}
        own = _own(w, SCENE)
        assert own["text"] == OS.USES_TEXT + OS.KEPT_TEXT % "idx0012.wav" and own["back"]
        if listed:
            rows = {r["k"]: r for r in w.state("audio")["rows"]}
            assert "Mine - own sound" in rows[A[10]]["rep"] and "Silence" in rows[A[11]]["rep"]
        # Undo unticks the box and takes both back; Redo puts them there again
        w.call("video.undo")
        _until(w, lambda: not _kinds(proj))
        assert not w.state("video")["own_sound"]
        w.call("video.undo", True)
        _until(w, lambda: len(_kinds(proj)) == 2)
        # the pick cleared: its sound goes with it, and Undo brings both back
        _clear(w, SCENE)
        _until(w, lambda: not _kinds(proj))
        assert "video_own_sound_done" not in _side(proj)
        w.call("video.undo")
        _until(w, lambda: len(_kinds(proj)) == 2)
        # another clip in its place: that one's sound
        _pick(w, SCENE, _clip(tmp_path / "mine" / "Other.mov", 1.0, tone=400))
        _until(w, lambda: _kinds(proj).get(10) == pytest.approx(400, abs=20))
        # one clip can go back to the game's sound with the box ticked
        w.call("video.own_sound", SCENE, False)
        _until(w, lambda: not _kinds(proj))
        assert _own(w, SCENE)["use"] == OS.USE_BUTTON


@needs_ffmpeg
def test_a_sound_the_user_replaced_is_left_alone(tmp_path, proj):
    from pinball_decryptor.webui import clip_own_sound as OS
    from tests.webui_harness import web_app
    mine = _clip(tmp_path / "mine" / "Mine.mov", 1.0, tone=700)
    song = tmp_path / "mine" / "song.wav"
    _wav(song, 300)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj)
        audio = w.window._by_ns["audio"]
        w.run(lambda: audio._assign_file(A[13], str(song)))
        w.run(lambda: audio._assign_file(A[11], str(song)))
        w.call("video.set_own_sound", True)
        _pick(w, NEXT, mine)
        _pick(w, SCENE, mine)
        _until(w, lambda: 10 in _kinds(proj))
        assert _side(proj)["audio"][A[13]] == str(song) and _side(proj)["audio"][A[11]] == str(song)
        own = _until(w, lambda: _own(w, NEXT) if _own(w, NEXT).get("text") else None)
        assert own["text"] == OS.YOURS_TEXT and not own["use"]
        # a sound taken off, or changed, on the Audio tab stays as the user left it
        w.run(lambda: audio._assign_file(A[10], str(song)))
        w.call("video.set_trim", True)
        w.call("video.set_trim", False)
        w.drain()
        assert _side(proj)["audio"][A[10]] == str(song)
        _clear(w, SCENE)
        w.drain()
        assert _side(proj)["audio"][A[10]] == str(song)


@needs_ffmpeg
def test_a_clip_whose_sound_is_shared_or_unknown_can_be_given_one(tmp_path, proj):
    from pinball_decryptor.webui import clip_own_sound as OS
    from tests.webui_harness import web_app
    mine = _clip(tmp_path / "mine" / "Mine.mov", 1.0, tone=700)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj)
        w.call("video.set_own_sound", True)
        _pick(w, SHARED, mine)
        _pick(w, LOST, mine)
        own = _until(w, lambda: _own(w, SHARED) if _own(w, SHARED).get("text") else None)
        assert own["text"] == OS.WHY_TEXT["shared"] % "shared2" and own["choose"]
        own = _until(w, lambda: _own(w, LOST) if _own(w, LOST).get("text") else None)
        assert own["text"] == OS.WHY_TEXT["unknown"] and own["choose"] == OS.CHOOSE_BUTTON
        assert not _kinds(proj)
        asked = []

        def ask(key, title, **kw):
            asked.append((title, kw["initialdir"]))
            return str(proj / A[12])
        w.window.ask_open = ask
        assert w.call("video.choose_clip_sound", LOST)
        assert asked == [("Choose the game's sound for lost.mp4", str(proj / "audio"))] or \
            asked[0][1].replace("/", os.sep) == str(proj / "audio")
        _until(w, lambda: 12 in _kinds(proj))
        assert _side(proj)["video_sound_links"] == {LOST: A[12]}
        w.call("video.select", LOST)
        w.drain()
        snd = w.state("video")["preview"]["sounds"]
        assert snd["head"] == OS.CHOSEN_HEAD and [i["rel"] for i in snd["items"]] == [A[12]]
        assert snd["own"]["text"] == OS.USES_TEXT and snd["own"]["forget"]
        assert w.call("video.forget_clip_sound", LOST)
        _until(w, lambda: not _kinds(proj))
        # a file from anywhere else is no sound of the game's
        w.window.ask_open = lambda *a, **kw: str(mine)
        assert not w.call("video.choose_clip_sound", LOST)


@needs_ffmpeg
def test_a_silent_clip_and_a_reopened_project_change_nothing(tmp_path, proj):
    from tests.webui_harness import web_app
    mine = _clip(tmp_path / "mine" / "Mine.mov", 1.0, tone=700)
    mute = _clip(tmp_path / "mine" / "Mute.mov", 1.0)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj)
        w.call("video.set_own_sound", True)
        _pick(w, NEXT, mute)
        _pick(w, SCENE, mine)
        _until(w, lambda: 10 in _kinds(proj))
        assert 13 not in _kinds(proj) and not _own(w, NEXT).get("text")
        made = sorted(os.listdir(proj / CT.CLIP_SOUNDS_DIR))
        before = _side(proj)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, proj)
        assert w.state("video")["own_sound"]
        assert _own(w, SCENE)["back"]
        after = _side(proj)
        assert after["audio"] == before["audio"] and after["video_own_sound_done"] == before["video_own_sound_done"]
        assert sorted(os.listdir(proj / CT.CLIP_SOUNDS_DIR)) == made


def test_resetting_the_videos_drops_their_sounds(tmp_path):
    from pinball_decryptor.core import project_reset, staged_changes
    ours = str(tmp_path / CT.CLIP_SOUNDS_DIR / "x.wav")
    staged_changes.save(str(tmp_path), {
        "audio": {A[10]: ours, A[11]: "song.wav"}, "video": {SCENE: "m.mov"},
        "video_own_sound_done": {SCENE: {"key": "k", "put": {A[10]: ours, A[11]: ours}, "kept": []}}})
    project_reset.drop_records(str(tmp_path), ["videos"])
    data = staged_changes.load(str(tmp_path))
    assert data["audio"] == {A[11]: "song.wav"} and "video_own_sound_done" not in data
