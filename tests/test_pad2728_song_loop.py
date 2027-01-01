"""PAD-2728 Use part of a song: the handles land on a beat, and the part plays round and round as it will be saved."""
import array
import hashlib
import json
import os
import shutil
import subprocess
import threading
import wave

import numpy as np
import pytest

from pinball_decryptor.core import audio, song_beats, song_cut
from tests.test_pad2313_song_cut import _cut, _ready, _song
from tests.test_webui_audio import _open, _project, _svc, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "core")
RATE = 16000
needs_ffmpeg = pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


# ------------------------------------------------------------------- the beats
def _write(path, x, rate=RATE, channels=1):
    data = (np.clip(x, -1, 1) * 30000).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(data, channels).tobytes())
    return str(path)


def _grid(first, last, seconds, off=0.3):
    """Beats from *first* to *last* a minute, the tempo drifting from one to the other."""
    t = [off]
    while t[-1] < seconds - 0.3:
        t.append(t[-1] + 60 / (first + (last - first) * t[-1] / seconds))
    return np.array(t)


def _drums(beats, seconds, hats=True, rate=RATE):
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.003, int(seconds * rate))
    k = np.arange(int(0.15 * rate)) / rate

    def hit(t, s):
        a = int(t * rate)
        x[a:a + len(s)] += s[:max(0, len(x) - a)]
    for i, t in enumerate(beats):
        hit(t, 0.6 * np.sin(2 * np.pi * 70 * k) * np.exp(-k * 25) if i % 2 == 0
            else 0.35 * rng.normal(0, 1, len(k)) * np.exp(-k * 35))
        if hats and i + 1 < len(beats):
            hit((t + beats[i + 1]) / 2, 0.1 * rng.normal(0, 1, len(k)) * np.exp(-k * 90))
    return x


@pytest.mark.parametrize("first,last", [(120, 120), (93.7, 93.7), (118, 124), (100, 140)])
def test_the_beats_of_a_song_also_when_its_tempo_drifts(tmp_path, first, last):
    want = _grid(first, last, 60)
    got = np.array(song_beats.beats(_write(tmp_path / "a.wav", _drums(want, 60))))
    assert len(got) == len(want)
    assert np.abs(got - want).max() < 0.02


@pytest.mark.parametrize("bpm", [70, 160, 168, 180])
@pytest.mark.parametrize("hats", [True, False])
def test_a_slow_or_fast_song_lands_on_what_is_played(tmp_path, bpm, hats):
    """Its double or half may be taken, never a tempo whose beats fall between the hits (168 was 112)."""
    want = _grid(bpm, bpm, 40)
    got = np.array(song_beats.beats(_write(tmp_path / "a.wav", _drums(want, 40, hats))))
    hits = np.sort(np.concatenate([want, (want[1:] + want[:-1]) / 2]))
    assert len(got) >= len(want) // 2
    assert max(np.abs(hits - t).min() for t in got) < 0.02
    ratio = (got[-1] - got[0]) / (len(got) - 1) / (60 / bpm)
    assert min(abs(ratio - r) for r in (0.5, 1, 2)) < 0.02


def test_a_song_without_a_beat_has_none(tmp_path):
    rng = np.random.default_rng(1)
    t = np.arange(30 * RATE) / RATE
    for name, x in {"tone": 0.3 * np.sin(2 * np.pi * 220 * t), "noise": rng.normal(0, 0.1, len(t)), "silence": t * 0,
                    "short": t[:RATE] * 0}.items():
        assert song_beats.beats(_write(tmp_path / (name + ".wav"), x)) == [], name


def test_looking_for_beats_can_be_stopped(tmp_path):
    song = _write(tmp_path / "a.wav", _drums(_grid(120, 120, 20), 20))
    assert song_beats.beats(song) and song_beats.beats(song, cancelled=lambda: True) == []


# ------------------------------------------------------------------- the window
@needs_ffmpeg
def test_the_window_gets_the_beats_after_the_song(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    one, two = _song(tmp_path / "one.wav", 1), _song(tmp_path / "two.wav", 2)
    looking, go, stopped = threading.Event(), threading.Event(), []

    def slow(path, cancelled):
        if path.endswith("song-1.wav"):
            looking.set()
            while not cancelled():
                go.wait(0.01)
            stopped.append(path)
            return [9.0]                                            # the beats of a song that has been dropped
        if path.endswith("song-3.wav"):
            raise ValueError("odd file")
        return [0.5, 1.0]
    monkeypatch.setattr(song_beats, "beats", slow)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        picks = [one, two, one]
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: picks.pop(0))
        w.call("audio.cut_open", rel)
        _ready(w)
        assert looking.wait(5) and _cut(w)["song"]["id"] == 1 and _cut(w)["beats"] is None     # shown before its beats
        scratch = tab._cut["dir"]
        assert w.call("audio.cut_pick")                             # another song, while it looks
        assert _wait(w, lambda: _cut(w)["beats"]) and stopped
        assert _cut(w)["song"]["id"] == 2 and _cut(w)["beats"] == {"id": 2, "at": [0.5, 1.0]}
        assert w.call("audio.cut_pick")
        assert _wait(w, lambda: _cut(w)["beats"] and _cut(w)["beats"]["id"] == 3)
        assert _cut(w)["beats"]["at"] == [] and not _cut(w)["error"]     # it can be cut all the same
        w.call("audio.cut_close")
        assert _wait(w, lambda: not os.path.exists(scratch))


@needs_ffmpeg
def test_closing_while_the_beats_are_looked_for(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    src = _song(tmp_path / "one.wav", 1)
    looking = threading.Event()

    def slow(path, cancelled):
        looking.set()
        while not cancelled():
            threading.Event().wait(0.01)
        return [0.5]
    monkeypatch.setattr(song_beats, "beats", slow)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, folder)
        tab = _svc(w)
        rel = next(iter(tab._by_rel))
        monkeypatch.setattr(tab, "_ask_path", lambda *a, **k: src)
        w.call("audio.cut_open", rel)
        _ready(w)
        assert looking.wait(5)
        scratch = tab._cut["dir"]
        w.call("audio.cut_close")
        assert _wait(w, lambda: not os.path.exists(scratch)) and not _cut(w)


# ------------------------------------------------------------------- the file
def _odd_song(path):
    a = array.array("h")
    for i in range(16000):
        a.extend([(i * 7919) % 60001 - 30000, (i * 104729) % 40009 - 20000])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(a.tobytes())
    return str(path)


@pytest.mark.parametrize("start,end,sha", [
    (0, 2, "a209c240c150d00569bc2963"), (0.25, 1.5, "1e1df7caa5fdb7770a1408a5"),
    (0.3333, 2, "a416f83b74f05015d46bc745"), (0, 1.0005, "e8969970ae9d443b34615f13")])
def test_the_same_numbers_save_the_same_file(tmp_path, start, end, sha):
    """What v2.274.0 wrote, to the byte."""
    song = _odd_song(tmp_path / "s.wav")
    with open(song_cut.save(song, start, end, str(tmp_path), song), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest()[:24] == sha


# ------------------------------------------------------------------- the page
def _node(tmp_path, script, *args):
    for name in ("songtime", "songloop"):
        shutil.copy(os.path.join(JS, name + ".js"), tmp_path / (name + ".mjs"))
    (tmp_path / "run.mjs").write_text(
        'import * as T from "./songtime.mjs"; import * as L from "./songloop.mjs"; import fs from "node:fs";\n' + script,
        encoding="utf-8")
    got = subprocess.run(["node", "run.mjs", *args], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


@needs_node
def test_where_a_handle_lands(tmp_path):
    got = _node(tmp_path, """
const b = [0.4, 0.9, 1.4, 1.9, 2.4, 9.0];
console.log(JSON.stringify({
  near: [T.nearestBeat(b, 1.1, 0, 10), T.nearestBeat(b, 1.2, 0, 10), T.nearestBeat(b, -3, 0, 10)],
  ends: [T.nearestBeat(b, 0.1, 0, 10, [0]), T.nearestBeat(b, 99, 1, 10, [10]), T.nearestBeat(b, 9.8, 1, 10, [10])],
  none: T.nearestBeat(b, 5, 0, 10),
  least: [T.nearestBeat(b, 1.38, 0, 1.35), T.nearestBeat(b, 0.95, 0.95, 10)],
  step: [T.beatStep(b, 0.9, 1, 0, 10), T.beatStep(b, 1, 1, 0, 10), T.beatStep(b, 1, -1, 0, 10), T.beatStep(b, 0.4, 4, 0, 10)],
  stop: [T.beatStep(b, 0.9, 1, 0, 0.95), T.beatStep(b, 0.4, -1, 0, 10, [0]), T.beatStep(b, 0.4, -1, 0, 10), T.beatStep(b, 2.4, 4, 0, 10, [10])],
  gap: [T.usualGap(b), T.usualGap([1])],
}));""")
    assert got["near"] == [0.9, 1.4, 0.4]
    assert got["ends"] == [0, 10, 10]
    assert got["none"] == 5                                  # a stretch without beats: free
    assert got["least"] == [0.9, 1.4]                        # never so close that nothing is left
    assert got["step"] == [1.4, 1.4, 0.9, 2.4]
    assert got["stop"] == [0.9, 0, 0.4, 10]
    assert got["gap"][0] == pytest.approx(0.5) and got["gap"][1] == 0


@needs_node
@pytest.mark.parametrize("start,end", [(0.25, 1.5), (0.3333, 2), (0, 1.0005), (0.0000625, 0.4), (0, 2), (1.1, 1.15)])
def test_what_plays_is_what_is_saved(tmp_path, start, end):
    """Twice round the part, piece by piece, is the saved file twice: no sample more or less at the join."""
    song = _odd_song(tmp_path / "s.wav")
    with wave.open(song_cut.save(song, start, end, str(tmp_path), song)) as w:
        want = array.array("h", w.readframes(w.getnframes()))
    got = _node(tmp_path, """
const file = fs.readFileSync("s.wav"), buf = file.buffer.slice(file.byteOffset, file.byteOffset + file.length);
const h = L.wavHead(buf), p = L.frames({ start: Number(process.argv[2]), end: Number(process.argv[3]) }, h.rate, h.total);
const data = new Int16Array(buf.slice(h.from)), out = [];
let at = p.a;
while (out.length < 2 * (p.b - p.a) * h.channels) {
  const q = L.piece(p, at, h.rate);
  for (let i = q.from; i < q.from + q.n; i++) for (let c = 0; c < h.channels; c++) out.push(L.faded(data[i * h.channels + c], i, p) + 0);
  at = q.from + q.n;
}
console.log(JSON.stringify({ h, out }));""", str(start), str(end))
    assert got["h"]["rate"] == 8000 and got["h"]["channels"] == 2 and got["h"]["total"] == 16000
    assert got["out"] == list(want) * 2


@needs_node
def test_a_drag_while_it_plays_never_sounds_twice(tmp_path):
    """Changes closer together than it takes to hear one: every sample is played once, in order."""
    _odd_song(tmp_path / "s.wav")
    got = _node(tmp_path, """
const file = fs.readFileSync("s.wav");
globalThis.fetch = async (u, { headers }) => { const [a, b] = headers.Range.slice(6).split("-").map(Number), s = file.subarray(a, b + 1);
  return { ok: true, status: 206, arrayBuffer: async () => s.buffer.slice(s.byteOffset, s.byteOffset + s.length) }; };
const all = [], param = { setValueAtTime() {}, linearRampToValueAtTime() {} };
const ctx = { currentTime: 0, sampleRate: 8000, state: "running", destination: {}, createGain: () => ({ gain: param, connect() {} }),
  createBuffer: (c, n) => ({ n, getChannelData: () => new Float32Array(n) }),
  createBufferSource() { const s = { connect() {}, start(t) { s.a = t; s.b = t + s.buffer.n / 8000; all.push(s); }, stop(t) { s.cut = t; } }; return s; } };
const l = new L.SongLoop("x", { context: () => ctx }), tick = () => new Promise((r) => setTimeout(r, 5));
await l.opening; await l.play({ start: 0.5, end: 1.5 }); await tick(); ctx.currentTime = 0.04;
const seen = [];
for (let i = 1; i <= 30; i++) { ctx.currentTime += 0.012; l.setPart({ start: 0.5, end: 1.5 + i * 0.01 }); await tick(); seen.push(l.now().t); }
const still = l.now().t; ctx.currentTime += 0.2;
l.setPart({ start: 1.2, end: 1.9 }); await tick(); ctx.currentTime += 0.05; const moved = l.now().t;
ctx.currentTime += 0.75; await tick(); const over = l.now();
l.close();
const spans = all.map((s) => [s.a, Math.min(s.b, s.cut === undefined ? 1e9 : s.cut)]).filter(([a, b]) => b - a > 1e-6).sort((a, b) => a[0] - b[0]);
console.log(JSON.stringify({ seen, still, moved, over, gaps: spans.slice(1).map(([a], i) => a - spans[i][1]) }));""")
    assert all(b > a for a, b in zip(got["seen"], got["seen"][1:]))         # the end moved: it plays on
    assert got["still"] == pytest.approx(0.5 + 0.04 + 0.36 - 0.03, abs=0.01)
    assert 1.2 <= got["moved"] < 1.3                                        # outside the new part: from its start
    assert got["over"]["round"] == 1 and 1.2 <= got["over"]["t"] < 1.4      # and over the join
    assert min(got["gaps"]) > -1e-6                                         # nothing on top of something else
