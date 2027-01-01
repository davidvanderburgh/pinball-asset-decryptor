"""PAD-2302: the waveform, level bars and playhead of a sound that is playing."""

import array
import base64
import json
import math
import os
import re
import shutil
import subprocess
import wave

import pytest

from pinball_decryptor.core import audio, audio_levels
from pinball_decryptor.webui import audio_media

_JS = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static", "js")
RATE = 22050


def _write(path, sides, rate=RATE):
    data = array.array("h", [v for frame in zip(*sides) for v in frame])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(len(sides))
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return str(path)


def _tone(seconds, amp):
    return [int(amp * math.sin(2 * math.pi * 441 * i / RATE)) for i in range(int(seconds * RATE))]


def _bytes(got):
    return base64.b64decode(got["levels"])


def test_silence_is_empty_and_full_scale_is_full(tmp_path):
    quiet = audio_levels.levels(_write(tmp_path / "a.wav", [[0] * RATE]))
    assert quiet["channels"] == 1 and set(_bytes(quiet)) == {0}
    loud = audio_levels.levels(_write(tmp_path / "b.wav", [_tone(1, 32767)]))
    assert set(_bytes(loud)) == {255} and len(_bytes(loud)) == 30
    assert loud["seconds"] == pytest.approx(1.0)
    assert min(p[0] for p in loud["peaks"]) < -0.99 and max(p[1] for p in loud["peaks"]) > 0.99


def test_a_side_that_is_silent_stays_empty(tmp_path):
    got = audio_levels.levels(_write(tmp_path / "a.wav", [_tone(1, 16384), [0] * RATE]))
    b = _bytes(got)
    assert got["channels"] == 2 and set(b[1::2]) == {0}
    assert all(abs(v - 255 * 54 / 60) <= 1 for v in b[0::2])       # half scale is 6 dB down


def test_the_level_changes_when_the_sound_does(tmp_path):
    b = _bytes(audio_levels.levels(_write(tmp_path / "a.wav", [_tone(1, 328) + _tone(1, 32767)])))
    assert max(b[:30]) < 100 and min(b[30:]) == 255


def test_short_sounds_and_columns(tmp_path):
    got = audio_levels.levels(_write(tmp_path / "a.wav", [[100, -200, 300]]))
    assert len(got["peaks"]) == 3 and len(_bytes(got)) == 1
    got = audio_levels.levels(_write(tmp_path / "b.wav", [_tone(3, 9000)]), columns=100)
    assert len(got["peaks"]) == 100


def test_unreadable_is_none_and_wav_needs_no_ffmpeg(tmp_path, monkeypatch):
    bad = tmp_path / "bad.ogg"
    bad.write_bytes(b"not a sound at all")
    empty = _write(tmp_path / "empty.wav", [[]])
    assert audio_levels.levels(str(bad)) is None
    assert audio_levels.levels(empty) is None
    assert audio_media.sound_levels(str(tmp_path / "gone.wav")) is None
    monkeypatch.setattr(audio, "find_ffmpeg", lambda: None)
    assert audio_levels.levels(str(bad)) is None
    assert set(_bytes(audio_levels.levels(_write(tmp_path / "a.wav", [_tone(1, 32767)])))) == {255}


@pytest.mark.skipif(not audio.find_ffmpeg(), reason="needs ffmpeg")
@pytest.mark.parametrize("sides", [1, 2])
def test_other_formats_come_through_ffmpeg(tmp_path, sides):
    src = _write(tmp_path / "a.wav", [_tone(2, 16384)] * sides)
    out = str(tmp_path / "a.flac")
    subprocess.run([audio.find_ffmpeg(), "-v", "error", "-i", src, out], check=True)
    got = audio_levels.levels(out)
    assert got["channels"] == sides and got["seconds"] == pytest.approx(2, abs=0.05)
    assert all(abs(v - 229) <= 3 for v in _bytes(got)[2:-2])


def test_levels_are_read_once_per_file(tmp_path, monkeypatch):
    path = _write(tmp_path / "a.wav", [_tone(1, 9000)])
    first = audio_media.sound_levels(path)
    monkeypatch.setattr(audio_levels, "levels", lambda p: pytest.fail("read again"))
    assert audio_media.sound_levels(path) == first


_CASES = r"""
import { openLevels, levelAt, ballistics, clockStep, peakLevel } from "./core/soundmeter.js";
const out = {};
out.peaks = [0, 1, 0.001, 0.0001, 10 ** (-30 / 20), 2].map(peakLevel);
const d = openLevels({ channels: 2, rate: 10, levels: Buffer.from([255, 0, 128, 64]).toString("base64") });
out.first = levelAt(d, 0.05); out.second = levelAt(d, 0.15); out.after = levelAt(d, 5); out.none = levelAt(null, 1);
out.boost = levelAt(d, 0.05, 6); out.cut = levelAt(d, 0.05, -30); out.mute = levelAt(d, 0.05, -Infinity);
let s = ballistics({ v: 0, hold: 0, age: 0 }, 0.9, 0.016); out.rise = s;
s = ballistics(s, 0, 0.5); out.fall = s;
for (let i = 0; i < 400; i++) s = ballistics(s, 0, 0.016); out.rest = s;
out.still = ballistics({ v: 1, hold: 1, age: 0 }, 0.2, 0.016, false);
// a player that says its time only 4 times a second: drawn 60 times a second it must move evenly, never back
let c = null, last = 0, big = 0, back = 0, off = 0;
for (let i = 0; i < 240; i++) {
  const t = i / 60; c = clockStep(c, Math.floor(t * 4) / 4, false, t);
  if (i > 20) { big = Math.max(big, c.t - last); back = Math.min(back, c.t - last); off = Math.max(off, Math.abs(c.t - t)); }
  last = c.t;
}
out.coarse = { big, back, off };
const at = clockStep(null, 1, false, 10);
out.seek = clockStep(at, 7, false, 10.02).t; out.loop = clockStep(clockStep(null, 9, false, 10), 3, false, 10.02).t;
out.paused = clockStep(at, 1, true, 12).t; out.stalled = clockStep(at, 1, false, 30).t;
out.end = clockStep(clockStep(null, 1.95, false, 10), 1.95, false, 10.2, 2).t;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_page_maths(tmp_path):
    with open(os.path.join(_JS, "core", "soundmeter.js"), encoding="utf-8") as f:
        src = f.read()
    (tmp_path / "core").mkdir()
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "core" / "soundmeter.js").write_text(src, encoding="utf-8")
    names = re.search(r"import \{([^}]*)\} from \"\./ui\.js\"", src).group(1)
    (tmp_path / "core" / "ui.js").write_text(
        "".join("export const %s = () => null;\n" % n.strip() for n in names.split(",")), encoding="utf-8")
    (tmp_path / "core" / "store.js").write_text("export const useEvent = () => null;\n", encoding="utf-8")
    (tmp_path / "run.js").write_text(_CASES, encoding="utf-8")
    r = subprocess.run(["node", "run.js"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["first"] == [1, 0]
    assert o["peaks"] == [0, 1, pytest.approx(0, abs=1e-9), 0, pytest.approx(0.5), 1]      # a microphone's, on the same 60 dB (PAD-2727)
    assert o["second"] == [pytest.approx(128 / 255), pytest.approx(64 / 255)]
    assert o["after"] == [0, 0] and o["none"] == [0]
    assert o["boost"] == [1, 0] and o["cut"] == [0.5, 0] and o["mute"] == [0, 0]
    assert o["rise"]["v"] == 0.9 and o["rise"]["hold"] == 0.9
    assert o["fall"]["v"] == pytest.approx(0.9 - 10 / 60) and o["fall"]["hold"] == 0.9
    assert o["rest"]["v"] == 0 and o["rest"]["hold"] == 0
    assert o["still"] == {"v": 0.2, "hold": 0.2, "age": 0}
    assert o["coarse"]["back"] >= 0 and o["coarse"]["big"] < 0.05 and o["coarse"]["off"] < 0.1
    assert o["seek"] == 7 and o["loop"] == 3 and o["paused"] == 1
    assert o["stalled"] <= 1.31 and o["end"] == 2
