"""PAD-2313 Use part of a song: a stretch of a song becomes a sound's replacement."""
import array
import json
import math
import os
import shutil
import subprocess
import threading
import wave

import pytest

from pinball_decryptor.core import audio, checksums, original_match, song_cut, staged_changes
from tests.test_webui_audio import AUDIO_MFRS, _open, _project, _svc, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
RATE = 8000
AMP = 9000
needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")


def _hz(second):
    return 200 + 100 * (int(second) // 10)          # another tone every ten seconds


def _song(path, seconds=90, channels=2, rate=RATE):
    """A song whose right side is half as loud as its left."""
    a = array.array("h")
    for i in range(int(seconds * rate)):
        v = AMP * math.sin(2 * math.pi * _hz(i / rate) * i / rate)
        a.extend([int(v), int(v / 2)][:channels])
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(a.tobytes())
    return str(path)


def _read(path):
    with wave.open(path) as w:
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        return [a[c::w.getnchannels()] for c in range(w.getnchannels())], w.getframerate()


def _tone_at(samples, rate, second):
    part = samples[int(second * rate):int((second + 0.5) * rate)]
    return sum(1 for x, y in zip(part, part[1:]) if x < 0 <= y) / 0.5


@pytest.fixture(scope="module")
def song90(tmp_path_factory):
    return _song(tmp_path_factory.mktemp("song") / "My song.wav")


# --------------------------------------------------------------------- the cut
@needs_ffmpeg
@pytest.mark.parametrize("ext", ["wav", "mp3"])
def test_29_seconds_from_the_middle(tmp_path, song90, ext):
    src = song90
    if ext == "mp3":
        src = str(tmp_path / "My song.mp3")
        subprocess.run([audio.find_ffmpeg(), "-v", "error", "-i", song90, "-b:a", "128k", src], check=True)
    before = open(src, "rb").read()
    wav = str(tmp_path / "d.wav")
    assert song_cut.decode(src, wav) is True
    path = song_cut.save(wav, 30, 59, str(tmp_path / "proj"), src)
    assert os.path.basename(path) == "My song (part).wav"
    sides, rate = _read(path)
    assert len(sides) == 2 and rate == RATE and len(sides[0]) == 29 * RATE
    for at in (1, 11, 21, 28):
        assert abs(_tone_at(sides[0], rate, at) - _hz(30 + at)) <= 4
    # the level is the song's own, on each side
    assert abs(max(sides[0]) - AMP) < AMP * 0.12 and abs(max(sides[1]) - AMP / 2) < AMP * 0.08
    assert [s[0] for s in sides] == [0, 0] and [s[-1] for s in sides] == [0, 0]
    assert open(src, "rb").read() == before


def test_the_songs_own_ends_are_not_faded(tmp_path):
    src = str(tmp_path / "flat.wav")
    with wave.open(src, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(array.array("h", [5000] * RATE).tobytes())
    whole, _ = _read(song_cut.save(src, 0, 1, str(tmp_path), src))
    assert set(whole[0]) == {5000}
    head, _ = _read(song_cut.save(src, 0, 0.5, str(tmp_path), src))
    assert head[0][0] == 5000 and head[0][-1] == 0


def test_no_file_is_ever_written_over(tmp_path):
    src = _song(tmp_path / "a.wav", 1)
    one, two = (song_cut.save(src, 0, 0.5, str(tmp_path), src) for _ in range(2))
    again = song_cut.save(src, 0, 0.5, str(tmp_path), two)          # a part of a part keeps the song's name
    assert [os.path.basename(p) for p in (one, two, again)] == ["a (part).wav", "a (part) 2.wav", "a (part) 3.wav"]
    with pytest.raises(song_cut.CutError, match="nothing left"):
        song_cut.save(src, 0.5, 0.51, str(tmp_path), src)
    assert sorted(os.listdir(tmp_path / "Cut songs")) == [".cuts.json", "a (part) 2.wav", "a (part) 3.wav", "a (part).wav"]


@needs_ffmpeg
@pytest.mark.parametrize("channels,want", [(1, 1), (6, 2)])
def test_mono_stays_mono_and_surround_becomes_stereo(tmp_path, channels, want):
    src = str(tmp_path / "s.wav")
    with wave.open(src, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(2 * channels * RATE))
    song_cut.decode(src, str(tmp_path / "d.wav"))
    sides, rate = _read(str(tmp_path / "d.wav"))
    assert len(sides) == want and rate == RATE and len(sides[0]) == RATE


def test_what_went_wrong_is_said(tmp_path, monkeypatch):
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not a song" * 100)
    if audio.find_ffmpeg():
        with pytest.raises(song_cut.CutError, match="no sound PAD can read"):
            song_cut.decode(str(junk), str(tmp_path / "d.wav"))
    monkeypatch.setattr(audio, "find_ffmpeg", lambda: None)
    with pytest.raises(song_cut.CutError, match="needs ffmpeg"):
        song_cut.decode(str(junk), str(tmp_path / "d.wav"))


@needs_ffmpeg
@pytest.mark.parametrize("ext", ["wav", "ogg"])
def test_the_build_puts_those_29_seconds_in_the_games_sound(tmp_path, song90, ext):
    from pinball_decryptor.core.audio_slots import scan_audio_slots, stage_replacements
    proj, rel = tmp_path / "proj", "sounds/track." + ext
    stock = _song(tmp_path / "stock.wav", 20, channels=1, rate=22050)
    os.makedirs(proj / "sounds")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-i", stock, str(proj / rel)], check=True)
    cut = song_cut.save(song90, 30, 59, str(proj), song90)
    slots = {s.rel_path: s for s in scan_audio_slots(str(proj))}
    assert list(slots) == [rel]                                     # the cut itself is not a sound of the game
    assert stage_replacements(slots, {rel: cut}) == (1, [])
    back = str(tmp_path / "back.wav")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-i", str(proj / rel), back], check=True)
    sides, rate = _read(back)
    assert len(sides) == 1 and rate == 22050                        # the game's own format
    assert abs(len(sides[0]) / rate - 29) < 0.05
    for at in (1, 11, 21, 28):
        assert abs(_tone_at(sides[0], rate, at) - _hz(30 + at)) <= 4


# --------------------------------------------------------------------- going back to a cut
def test_a_cut_knows_its_song(tmp_path):
    proj, src = str(tmp_path / "proj"), _song(tmp_path / "mine" / "a.wav", 2)
    cut = song_cut.save(src, 0.5, 1.5, proj, src)
    assert song_cut.find(proj, cut) == {"source": os.path.normpath(src), "start": 0.5, "end": 1.5}
    assert song_cut.find(proj, src) is None
    _song(src, 3)                                                   # another song under the same name
    assert song_cut.find(proj, cut) is None
    os.remove(src)
    assert song_cut.find(proj, cut) is None
    (tmp_path / "proj" / "Cut songs" / song_cut.INDEX).write_text("[]")
    assert song_cut.find(proj, cut) is None


def test_a_moved_project_finds_its_cuts_and_their_songs(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    src = _song(old / "Split songs" / "a (music).wav", 2)
    cut = song_cut.save(src, 0.5, 1.5, str(old), src)
    staged_changes.save(str(old), {"audio": {"audio/a.wav": cut}})
    shutil.move(str(old), str(new))
    got = staged_changes.load(str(new))["audio"]["audio/a.wav"]
    assert got == str(new / "Cut songs" / "a (music) (part).wav")
    assert song_cut.find(str(new), got)["source"] == str(new / "Split songs" / "a (music).wav")


def test_the_cuts_are_not_game_files():
    assert checksums.CUT_SONGS_DIR in checksums.NON_ASSET_DIRS
    assert {checksums.CUT_SONGS_DIR, checksums.SPLIT_SONGS_DIR} <= original_match._EXTRACT_SKIP


# --------------------------------------------------------------------- the window
def _cut(w):
    return w.state("audio").get("song_cut")


def _ready(w):
    assert _wait(w, lambda: _cut(w) and not _cut(w)["busy"]), _cut(w)


@needs_ffmpeg
@pytest.mark.parametrize("mfr,era", AUDIO_MFRS + [("pedretti", None)])
def test_a_part_goes_in_the_slot_on_every_maker(tmp_path, monkeypatch, mfr, era):
    names = ()
    if mfr == "pedretti":                               # its tab lists one folder of decoded sounds
        from pinball_decryptor.plugins.pedretti.manufacturer import SOUNDS_DIR
        names = ([SOUNDS_DIR + "/a.wav", SOUNDS_DIR + "/b.wav"],)
    folder = _project(tmp_path, *names)
    src = _song(tmp_path / "mine" / "My song.wav", 3)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        stock = float(tab._by_rel[rel].duration or 0)
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: src)
        assert "Use part of a song…" in [i.get("label") for i in w.call("audio.menu", rel)]
        got = w.call("audio.menu_action", "part", rel)              # no replacement yet: it asks for a song
        assert got["open"] == "cut" and got["data"]["rel"] == rel and got["data"]["stock"] == stock
        _ready(w)
        song = _cut(w)["song"]
        assert _cut(w)["name"] == "My song.wav" and song["seconds"] == 3 and song["start"] == 0
        assert song["end"] == pytest.approx(stock or 3)             # as long as the original
        scratch = tab._cut["dir"]
        assert "handles" in w.call("audio.cut_use", 1.0, 1.0)
        assert w.call("audio.cut_use", 1.25, 2.0) is True
        path = tab._assign[rel]
        assert path == os.path.join(folder, "Cut songs", "My song (part).wav") and song_cut.seconds(path) == 0.75
        assert not _cut(w) and _wait(w, lambda: not os.path.exists(scratch))
        assert _wait(w, lambda: (staged_changes.load(folder).get("audio") or {}).get(rel) == path)
        # opened on the part again: the whole song, with the handles where they were
        w.call("audio.cut_open", rel)
        _ready(w)
        song = _cut(w)["song"]
        assert (_cut(w)["name"], song["seconds"], song["start"], song["end"]) == ("My song.wav", 3, 1.25, 2.0)
        w.call("audio.cut_close")
        # the song is gone: the part itself
        os.remove(src)
        w.call("audio.cut_open", rel)
        _ready(w)
        assert _cut(w)["name"] == "My song (part).wav" and _cut(w)["song"]["seconds"] == 0.75
        w.call("audio.cut_close")
        # a new scan lists the game's sounds only
        rows = set(tab._by_rel)
        _open(w, folder)
        assert set(tab._by_rel) == rows and not [r for r in rows if "Cut songs" in r]


@needs_ffmpeg
def test_another_song_and_one_that_cannot_be_read(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    one, two = (_song(tmp_path / n, 1) for n in ("one.wav", "two.wav"))
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"x" * 500)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        picks = []
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: picks.pop(0))
        assert w.call("audio.cut_open", "nope.wav") is None
        picks[:] = [""]
        assert w.call("audio.cut_open", rel) is None and not _cut(w)       # nothing picked: no window
        picks[:] = [one, str(junk), two, ""]
        assert w.call("audio.cut_open", rel)
        _ready(w)
        assert w.call("audio.cut_pick")
        _ready(w)
        assert "no sound PAD can read" in _cut(w)["error"] and _cut(w)["song"] is None
        assert w.call("audio.cut_pick")
        _ready(w)
        assert _cut(w)["name"] == "two.wav" and not _cut(w)["error"]
        assert w.call("audio.cut_pick") is False and _cut(w)["name"] == "two.wav"


def test_closing_while_the_song_is_read(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    src = _song(tmp_path / "one.wav", 1)
    started, stopped = threading.Event(), threading.Event()

    def slow(source, dest, cancelled):
        started.set()
        while not cancelled():
            stopped.wait(0.01)
        stopped.set()
        return False
    monkeypatch.setattr(song_cut, "decode", slow)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: src)
        w.call("audio.cut_open", rel)
        assert started.wait(5) and _cut(w)["busy"]
        scratch = tab._cut["dir"]
        w.call("ui.pick_manufacturer", "jjp")                       # another maker closes it as well
        assert stopped.wait(5) and not _cut(w)
        assert _wait(w, lambda: not os.path.exists(scratch)) and not _cut(w)


# --------------------------------------------------------------------- PAD-2391
@needs_ffmpeg
@pytest.mark.parametrize("ticked", [False, True])
def test_a_scan_leaves_the_window_open(tmp_path, monkeypatch, ticked):
    """The window and the "Cut to the original's length" box shared one key: a scan that finished shut the window."""
    folder = _project(tmp_path)
    src = _song(tmp_path / "one.wav", 3)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, folder)
        w.call("audio.set_cut", ticked)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: src)
        got = w.call("audio.cut_open", rel)
        _ready(w)
        shown = _cut(w)
        # all the page needs to open it is in the state, not only in the call's answer
        assert {k: shown[k] for k in ("rel", "slot", "stock", "limit")} == got
        assert w.state("audio")["cut"] is ticked
        _open(w, folder)                                            # the scan
        assert _cut(w) == shown and w.state("audio")["cut"] is ticked
        assert w.call("audio.cut_use", 1.0, 2.0) is True
        assert song_cut.seconds(tab._assign[rel]) == 1 and not _cut(w)
        assert w.state("audio")["cut"] is ticked


def test_no_tab_sets_a_key_that_is_a_control(tmp_path):
    """A control's key (``self.var``) is written through the control only: ``self.set`` of it, in the tab or one of its
    mixins, is two things sharing a name."""
    import ast
    import inspect
    with web_app(tmp_path, mfr="jjp") as w:
        tabs = dict(w.window._by_ns)
    assert "cut" in tabs["audio"]._vars
    clash = set()
    for ns, tab in tabs.items():
        for cls in type(tab).__mro__[:-1]:
            for node in ast.walk(ast.parse(inspect.getsource(inspect.getmodule(cls)))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set"
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"):
                    clash |= {(ns, k.arg) for k in node.keywords if k.arg in getattr(tab, "_vars", {})}
    assert not clash


# --------------------------------------------------------------------- what is typed
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_typed_times(tmp_path):
    shutil.copy(os.path.join(JS, "core", "songtime.js"), tmp_path / "songtime.mjs")
    (tmp_path / "run.mjs").write_text("""
import { parseTime, showTime, startAt, madeLong } from "./songtime.mjs";
console.log(JSON.stringify({
  read: ["1:05.5", "65.5", "65,5", " 0:29 ", "29", ".5", "", "abc", "1:75", "-3", "1:02:03", "1:75:00"].map(parseTime),
  show: [0, 29, 65.5, 59.999, 90, 5758.1].map(showTime),
  start: [startAt({ start: 0, end: 29 }, 30, 90, .05), startAt({ start: 0, end: 29 }, 80, 90, .05), startAt({ start: 0, end: 29 }, 500, 90, .05)],
  long: [madeLong({ start: 30, end: 40 }, 29, 90, .05), madeLong({ start: 80, end: 90 }, 29, 90, .05), madeLong({ start: 5, end: 9 }, 500, 90, .05), madeLong({ start: 5, end: 9 }, 0, 90, .05)],
}));""", encoding="utf-8")
    got = json.loads(subprocess.run(["node", "run.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout)
    assert got["read"] == [65.5, 65.5, 65.5, 29, 29, 0.5, None, None, None, None, 3723, None]
    assert got["show"] == ["0:00.00", "0:29.00", "1:05.50", "1:00.00", "1:30.00", "1:35:58.10"]
    assert got["start"] == [{"start": 30, "end": 59}, {"start": 80, "end": 90}, {"start": 89.95, "end": 90}]
    assert got["long"] == [{"start": 30, "end": 59}, {"start": 61, "end": 90}, {"start": 0, "end": 90}, {"start": 5, "end": 5.05}]
