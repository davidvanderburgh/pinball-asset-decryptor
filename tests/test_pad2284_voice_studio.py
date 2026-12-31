"""PAD-2284 Voice studio: a line typed or recorded in the Replace Audio tab becomes a sound's replacement."""
import array
import json
import math
import os
import shutil
import sys
import time
import types

import pytest

from pinball_decryptor.core import checksums, staged_changes, voice_record, voice_takes, voice_text, voice_tts
from tests.test_webui_audio import AUDIO_MFRS, _open, _project, _svc, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RATE = 24000


def _tone(seconds, amp, rate=RATE):
    return array.array("h", (int(amp * math.sin(2 * math.pi * 220 * i / rate)) for i in range(int(seconds * rate))))


def _take(path, lead=0.5, said=1.0, tail=0.7, amp=3000, rate=RATE):
    a = _tone(lead, 0, rate) + _tone(said, amp, rate) + _tone(tail, 0, rate)
    voice_record.write_wav(str(path), a, rate)
    return str(path)


# --------------------------------------------------------------------- takes
def test_the_handles_start_around_what_is_said(tmp_path):
    p = _take(tmp_path / "t.wav")
    start, end = voice_takes.even_out(p)
    assert 0.4 <= start <= 0.5 and 1.5 <= end <= 1.65
    samples, _ = voice_takes.read_wav(p)
    assert 28000 < max(samples) <= 32767                # heard before it is kept at the level it goes in


def test_a_silent_take_keeps_its_whole_length():
    assert voice_takes.spoken_part(array.array("h", [0] * RATE), RATE) == (0.0, 1.0)


def test_the_kept_part_is_saved_and_never_over_another(tmp_path):
    src, proj = _take(tmp_path / "t.wav"), tmp_path / "proj"
    one = voice_takes.save(src, 0.5, 1.5, str(proj), 'idx0001 - "What?" <a>')
    two = voice_takes.save(src, 0.5, 1.5, str(proj), 'idx0001 - "What?" <a>')
    assert one != two and os.path.dirname(one) == str(proj / checksums.VOICE_STUDIO_DIR)
    samples, rate = voice_takes.read_wav(one)
    assert rate == RATE and len(samples) == RATE
    assert samples[0] == 0 and samples[-1] == 0 and 28000 < max(samples) <= 32767
    assert sorted(os.listdir(os.path.dirname(one))) == sorted(map(os.path.basename, (one, two)))


def test_nothing_between_the_handles_is_refused(tmp_path):
    with pytest.raises(ValueError, match="nothing left"):
        voice_takes.save(_take(tmp_path / "t.wav"), 1.0, 1.01, str(tmp_path), "x")
    assert not (tmp_path / checksums.VOICE_STUDIO_DIR).exists() or not os.listdir(
        tmp_path / checksums.VOICE_STUDIO_DIR)


@pytest.mark.parametrize("name,want", [("CON", "Take CON"), ("...", "Take"), ("a/b:c", "a b c")])
def test_every_system_takes_the_file_name(name, want):
    assert voice_takes._file_name(name) == want


# --------------------------------------------------------------------- recorder
class _FakeSd(types.SimpleNamespace):
    """A sounddevice with one microphone that opens only the way *ok* says."""

    def __init__(self, ok, channels=6):
        super().__init__(opened=[], ok=ok, closed=0, default=types.SimpleNamespace(hostapi=0))
        dev = {"name": "Mic  One", "max_input_channels": channels, "default_samplerate": 48000.0,
               "hostapi": 0, "index": 0, "max_output_channels": 0}
        self.dev = dev

    def query_devices(self, device=None, kind=None):
        return dict(self.dev) if device is not None or kind else [dict(self.dev)]

    def query_hostapis(self, index=None):
        api = {"name": "Windows WASAPI", "devices": [0], "default_input_device": 0}
        return api if index is not None else [api]

    def WasapiSettings(self, **kw):
        return kw

    def RawInputStream(self, **kw):
        self.opened.append((kw["samplerate"], kw["channels"]))
        if not self.ok(kw):
            raise RuntimeError("Invalid number of channels")
        sd = self
        return types.SimpleNamespace(start=lambda: None, stop=lambda: None,
                                     close=lambda: setattr(sd, "closed", sd.closed + 1), cb=kw["callback"])


@pytest.fixture
def fake_sd(monkeypatch):
    def put(ok, **kw):
        sd = _FakeSd(ok, **kw)
        monkeypatch.setattr(voice_record, "_sounddevice", lambda: sd)
        return sd
    return put


def test_a_microphone_with_many_channels_opens_with_all_of_them(fake_sd, tmp_path):
    sd = fake_sd(lambda kw: kw["channels"] == 6)
    levels = []
    rec = voice_record.Recorder("Mic One", on_level=lambda p, s: levels.append((p, s)))
    assert sd.opened[-1] == (48000, 6)
    mono = _tone(0.5, 8000, 48000)
    six = array.array("h", (v for v in mono for _ in range(6)))
    rec.feed(six.tobytes())
    got = rec.stop(str(tmp_path / "r.wav"))
    assert got == {"seconds": 0.5, "clipped": False} and sd.closed == 1
    samples, rate = voice_takes.read_wav(str(tmp_path / "r.wav"))
    assert rate == 48000 and samples == mono
    assert abs(levels[-1][0] - 8000 / 32767) < 0.01 and levels[-1][1] == 0.5


def test_what_went_wrong_is_said(fake_sd, tmp_path):
    fake_sd(lambda kw: False)
    with pytest.raises(voice_record.RecordError, match="could not be opened"):
        voice_record.Recorder()
    with pytest.raises(voice_record.RecordError, match="not connected any more"):
        voice_record.Recorder("Gone")
    fake_sd(lambda kw: True)
    with pytest.raises(voice_record.RecordError, match="Nothing was recorded"):
        voice_record.Recorder().stop(str(tmp_path / "r.wav"))
    rec = voice_record.Recorder()
    rec.feed(bytes(rec.rate * 2 * rec._channels))
    with pytest.raises(voice_record.RecordError, match="silent"):
        rec.stop(str(tmp_path / "r.wav"))
    rec = voice_record.Recorder()
    rec.feed((array.array("h", [32767, -32768] * rec.rate * rec._channels)).tobytes())
    assert rec.stop(str(tmp_path / "r.wav"))["clipped"] is True


def test_a_recording_ends_at_the_longest_take(fake_sd, monkeypatch):
    fake_sd(lambda kw: True)
    monkeypatch.setattr(voice_record, "MAX_SECONDS", 1)
    full = []
    rec = voice_record.Recorder(on_full=lambda: full.append(1))
    block = _tone(0.4, 5000, rec.rate).tobytes()
    for _ in range(5):
        rec.feed(block)
    assert full == [1] and len(rec._samples) == rec.rate
    rec.cancel()


@pytest.mark.skipif(sys.platform == "win32", reason="the recording command is for a Linux without PortAudio")
def test_the_linux_command_records(monkeypatch, tmp_path):
    raw = tmp_path / "raw"
    raw.write_bytes(_tone(0.5, 6000, voice_record.RATE).tobytes())
    monkeypatch.setattr(voice_record, "_sounddevice", lambda: None)
    monkeypatch.setattr(voice_record, "_command", lambda: ["cat", str(raw)])
    rec = voice_record.Recorder()
    rec._pump.join(5)
    assert abs(rec.stop(str(tmp_path / "r.wav"))["seconds"] - 0.5) < 0.01


# --------------------------------------------------------------------- words
def test_figures_are_read_out():
    assert voice_text.number_words(1984) and "thousand" in voice_text.number_words(2000)
    assert "million" in voice_text.spell_out("Score 1,000,000 now").lower()
    assert "dollar" in voice_text.spell_out("$5").lower()


# --------------------------------------------------------------------- the project folder
def test_a_moved_project_finds_its_own_takes(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for p in (old, new):
        p.mkdir()
    take = voice_takes.save(_take(tmp_path / "t.wav"), 0.5, 1.5, str(old), "a")
    outside = tmp_path / "Voice studio.wav"
    staged_changes.save(str(old), {"audio": {"audio/a.wav": take, "audio/b.wav": str(outside)}})
    shutil.rmtree(new)
    shutil.move(str(old), str(new))
    got = staged_changes.load(str(new))["audio"]
    assert got["audio/a.wav"] == str(new / "Voice studio" / os.path.basename(take))
    assert got["audio/b.wav"] == str(outside)


def test_the_takes_are_not_game_files():
    assert checksums.VOICE_STUDIO_DIR in checksums.NON_ASSET_DIRS


# --------------------------------------------------------------------- the dialog
class _FakeSpeaker:
    closed = 0

    def say(self, text, voice, speed, out):
        if "bad" in text:
            raise voice_tts.VoiceError("The voice stopped.")
        _take(out)
        return {"seconds": 2.2, "guessed": ["Mothra"] if "Mothra" in text else []}

    def close(self):
        _FakeSpeaker.closed += 1


@pytest.fixture
def voices(monkeypatch):
    monkeypatch.setattr(voice_tts, "Speaker", _FakeSpeaker)
    monkeypatch.setattr(voice_tts, "missing", lambda: [])
    monkeypatch.setattr(voice_tts, "why_not", lambda: "")
    _FakeSpeaker.closed = 0


def _voice(w):
    return w.state("audio").get("voice")


def _idle(w):
    assert _wait(w, lambda: _voice(w) and not _voice(w)["busy"]), _voice(w)


@pytest.mark.parametrize("mfr,era", AUDIO_MFRS + [("pedretti", None)])
def test_a_typed_line_goes_in_the_slot_on_every_maker(tmp_path, voices, mfr, era):
    names = ()
    if mfr == "pedretti":                               # its tab lists one folder of decoded sounds
        from pinball_decryptor.plugins.pedretti.manufacturer import SOUNDS_DIR
        names = ([SOUNDS_DIR + "/a.wav", SOUNDS_DIR + "/b.wav"],)
    folder = _project(tmp_path, *names)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, folder)
        rel = next(iter(_svc(w)._by_rel))
        got = w.call("audio.voice_open", rel)
        assert got["rel"] == rel and got["voices"] and got["kind"] == "type"
        assert w.call("audio.voice_say", "Mothra is here", got["voice"], 1.1)
        _idle(w)
        take = _voice(w)["takes"]["type"]
        assert take["guessed"] == ["Mothra"] and 0.4 <= take["start"] < take["end"] <= 1.7
        assert w.call("audio.voice_use", "type", take["start"], take["end"]) is True
        path = _svc(w)._assign[rel]
        assert os.path.dirname(path) == os.path.join(folder, "Voice studio") and os.path.isfile(path)
        assert _wait(w, lambda: (staged_changes.load(folder).get("audio") or {}).get(rel) == path)
        assert _voice(w) is None
        assert _wait(w, lambda: _FakeSpeaker.closed == 1)


def test_a_recorded_line_goes_in_the_slot(tmp_path, voices, fake_sd):
    fake_sd(lambda kw: True)
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        rel = next(iter(_svc(w)._by_rel))
        w.call("audio.voice_open", rel)
        assert w.call("audio.voice_record_start", "Mic One")
        assert _wait(w, lambda: _voice(w).get("recording"))
        rec = _svc(w)._vs["recorder"]
        assert not w.call("audio.voice_record_start", "Mic One")            # one at a time
        rec.feed((_tone(0.3, 0, rec.rate) + _tone(0.8, 9000, rec.rate) + _tone(0.4, 0, rec.rate)).tobytes())
        assert w.call("audio.voice_record_stop")
        _idle(w)
        take = _voice(w)["takes"]["record"]
        assert abs(take["seconds"] - 1.5) < 0.01 and not _voice(w)["recording"] and not take["clipped"]
        assert "handles" in w.call("audio.voice_use", "record", 1.0, 1.0)
        assert w.call("audio.voice_use", "record", take["start"], take["end"]) is True
        assert os.path.isfile(_svc(w)._assign[rel])
        # what was picked last is what it opens with
        again = w.call("audio.voice_open", rel)
        assert again["kind"] == "record" and again["input"] == "Mic One"


def test_an_error_is_shown_and_closing_ends_everything(tmp_path, voices, fake_sd):
    sd = fake_sd(lambda kw: True)
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        rel = next(iter(_svc(w)._by_rel))
        assert w.call("audio.voice_open", "nope.wav") is None
        w.call("audio.voice_open", rel)
        scratch = _svc(w)._vs["dir"]
        w.call("audio.voice_say", "bad line", voice_tts.DEFAULT_VOICE, 1.0)
        _idle(w)
        assert _voice(w)["error"] == "The voice stopped." and not _voice(w)["takes"]
        w.call("audio.voice_record_start", "")
        assert _wait(w, lambda: _voice(w).get("recording"))
        w.call("audio.voice_close")
        assert _wait(w, lambda: sd.closed == 1 and _FakeSpeaker.closed == 1 and not os.path.exists(scratch))
        assert not _svc(w)._assign and _voice(w) is None


def test_the_microphones_are_not_listed_afresh_while_sound_plays(tmp_path, voices, monkeypatch):
    from pinball_decryptor.webui import preview_audio
    asked = []
    monkeypatch.setattr(voice_record, "why_not", lambda: "")
    monkeypatch.setattr(voice_record, "inputs", lambda refresh=True: asked.append(refresh) or ["Mic One"])
    monkeypatch.setattr(preview_audio, "open_streams", set())      # an earlier test may have left one open
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("audio.voice_open", next(iter(_svc(w)._by_rel)))
        svc = _svc(w)
        assert svc.voice_inputs() == {"why": "", "names": ["Mic One"]}
        monkeypatch.setattr(preview_audio, "open_streams", {object()})
        svc.voice_inputs()
    assert asked == [True, False]


# --------------------------------------------------------------------- the packed apps
def test_the_packed_apps_carry_it():
    def read(*p):
        with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
            return f.read()
    mac = read("installer", "build_macos.sh")
    assert "NSMicrophoneUsageDescription" in mac and "sounddevice" in mac
    assert mac.index("NSMicrophoneUsageDescription") < mac.rindex("codesign")
    assert "sounddevice" in read("requirements", "requirements-build.txt")
    assert "--voice-worker" in read("installer", "pyinstaller_entry.py")


def test_a_pack_without_the_voice_is_named(monkeypatch):
    from pinball_decryptor.webui import bundle_check
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    assert any("onnxruntime" in p for p in bundle_check.voice_problems())


# -- PAD-2695: the model overflows on some lines, and that is never saved as silence

def _model(bad):
    """A voice whose model gives not-a-number at the speeds *bad* says, and the speeds it was asked for."""
    np = pytest.importorskip("numpy")
    asked = []

    def run(_names, feed):
        speed = round(float(feed["speed"][0]), 3)
        asked.append(speed)
        return [np.full((1, 100), np.nan if bad(speed) else 0.5, np.float32)]
    v = voice_tts._Voice.__new__(voice_tts._Voice)
    v.np, v.session = np, types.SimpleNamespace(run=run)
    v.words = {False: voice_text.Lexicon({"shoot": "ʃˈut"}, {}, False)}
    v.styles = {"am_fenrir": np.zeros((voice_tts.MAX_IDS + 1, 1, 256), np.float32)}
    return v, asked


def test_a_line_the_model_overflows_on_is_said_at_a_speed_next_to_it():
    v, asked = _model(lambda s: s in (1.0, 1.01))
    samples, _guessed = v.speak("Shoot", "am_fenrir", 1.0)
    assert asked == [1.0, 1.01, 0.99] and abs(samples).min() > 0


def test_a_good_line_is_asked_for_once():
    v, asked = _model(lambda s: False)
    v.speak("Shoot", "am_fenrir", 1.25)
    assert asked == [1.25]


def test_a_line_that_never_sounds_is_an_error_and_no_file(monkeypatch, tmp_path):
    v, asked = _model(lambda s: True)
    out, sent = tmp_path / "x.wav", []
    monkeypatch.setattr(voice_tts, "_Voice", lambda cfg: v)
    monkeypatch.setattr(voice_tts, "send_reply", lambda **kw: sent.append(kw))
    monkeypatch.setattr(sys, "stdin", [
        '{"text": "Shoot", "voice": "am_fenrir", "speed": 1.0, "out": %s}' % json.dumps(str(out))])
    voice_tts.worker_main(["{}"])
    assert sent[-1] == {"error": voice_tts.NO_SOUND} and not out.exists()
    assert len(asked) == len(voice_tts.NUDGES)
