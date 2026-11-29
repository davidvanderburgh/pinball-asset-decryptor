"""PR #58 review: the Apple Silicon (Metal) Whisper worker, end to end over
its real pipes.

Metal cannot run on this PC, so a stand-in ``_pywhispercpp`` module (put on
the worker's PYTHONPATH) plays the native binding: it reports the same init
log lines whisper.cpp prints, and answers ``whisper_full`` with fixed text.
Everything else is the shipped code: the worker subprocess, its JSON
protocol, faster-whisper's audio decode, and the parent's fallback to the
CPU when the worker refuses to start or dies mid-run.
"""
import os
import struct
import sys
import textwrap
import wave
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import transcribe, transcribe_metal

pytest.importorskip("faster_whisper")
pytest.importorskip("numpy")

FAKE = textwrap.dedent('''
    import os
    import faster_whisper.vad as _vad

    # Every clip counts as all speech, so whisper_full is reached.
    _vad.get_speech_timestamps = lambda audio, *_a, **_k: (
        [{"start": 0, "end": len(audio)}] if len(audio) else [])

    WHISPER_SAMPLING_GREEDY = 0
    WHISPER_SAMPLE_RATE = 16000
    _log = None

    class _P:
        pass

    def whisper_context_default_params():
        return _P()

    def whisper_full_default_params(_strategy):
        return _P()

    def whisper_log_set(cb):
        global _log
        _log = cb

    def whisper_init_from_file_with_params(path, params):
        assert params.use_gpu is True
        _log(2, "whisper_init_state: compute buffer (decode) =   10.00 MB\\n")
        backend = os.environ.get("FAKE_BACKEND", "MTL0")
        _log(2, "whisper_backend_init_gpu: using %s backend\\n" % backend)
        return object()

    _calls = 0

    def whisper_full(ctx, params, pcm, n):
        global _calls
        _calls += 1
        assert params.language == "en" and params.no_context is True
        return 1 if _calls == int(os.environ.get("FAKE_FAIL_ON", "0")) else 0

    def whisper_full_n_segments(ctx):
        return 1

    def whisper_full_get_segment_text(ctx, i):
        return b" pinball wizard"

    def whisper_free(ctx):
        pass
''')


def _wav(path, seconds=0.5, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(struct.pack("<%dh" % n, *([1000, -1000] * (n // 2))))
    return str(path)


@pytest.fixture
def fake_binding(tmp_path, monkeypatch):
    d = tmp_path / "fakebinding"
    d.mkdir()
    (d / "_pywhispercpp.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        [str(d)] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep)
                    if p]))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    model = tmp_path / "ggml-tiny.en.bin"
    model.write_bytes(b"x")
    return str(model)


def test_worker_answers_each_clip_over_its_pipes(tmp_path, fake_binding):
    clips = [_wav(tmp_path / f"idx{i}.wav", seconds=0.5 + i) for i in range(2)]
    model = transcribe_metal.MetalModel(fake_binding)
    try:
        for i, clip in enumerate(clips):
            segments, info = model.transcribe(
                clip, vad_parameters={"min_silence_duration_ms": 250})
            assert [s.text for s in segments] == [" pinball wizard"]
            assert info.duration == pytest.approx(0.5 + i, abs=0.01)
        # A clip it cannot read is that clip's error, not the worker's end.
        with pytest.raises(RuntimeError) as e:
            model.transcribe(str(tmp_path / "missing.wav"),
                             vad_parameters={"min_silence_duration_ms": 250})
        assert not isinstance(e.value, transcribe_metal.MetalError)
        segments, _info = model.transcribe(
            clips[0], vad_parameters={"min_silence_duration_ms": 250})
        assert [s.text for s in segments] == [" pinball wizard"]
    finally:
        model.close()
    assert model.process.poll() == 0


def test_worker_refuses_when_metal_was_not_picked(fake_binding, monkeypatch):
    monkeypatch.setenv("FAKE_BACKEND", "CPU")
    with pytest.raises(transcribe_metal.MetalError, match="Metal"):
        transcribe_metal.MetalModel(fake_binding)


def test_run_carries_on_on_cpu_when_the_worker_dies(tmp_path, fake_binding,
                                                     monkeypatch):
    """Clip 2's inference fails: the worker exits, clip 2 is redone on the
    CPU model and clip 3 follows it there; clip 1's Metal row stands."""
    monkeypatch.setenv("FAKE_FAIL_ON", "2")
    wavs = [_wav(tmp_path / f"idx{i}.wav") for i in range(3)]

    class Cpu:
        calls = []

        def transcribe(self, path, **_options):
            self.calls.append(path)
            return [SimpleNamespace(text="cpu")], SimpleNamespace(duration=0.5)

    cpu = Cpu()
    logs = []
    pipe = transcribe.TranscribePipeline(
        str(tmp_path), lambda *a: logs.append(a), lambda *a: None,
        lambda *a: None, lambda *a: None)
    monkeypatch.setattr(pipe, "_load_cpu_model", lambda: cpu)
    model = transcribe_metal.MetalModel(fake_binding)
    try:
        rows, counts = pipe._transcribe_in_order(wavs, model, accelerator="Metal")
    finally:
        model.close()
    assert [r[2] for r in rows] == ["pinball wizard", "cpu", "cpu"]
    assert cpu.calls == wavs[1:]
    assert counts["speech"] == 3
    assert any("Continuing on CPU" in str(a) for a in logs)


def test_metal_download_shows_progress_and_falls_back(tmp_path, monkeypatch):
    """No cached Metal model: the download runs under the live MB watcher
    (pointed at the Metal cache), then a worker that cannot start sends the
    run to the CPU path."""
    events = []
    pipe = transcribe.TranscribePipeline(
        str(tmp_path), lambda *a: None, lambda *a: None, lambda *a: None,
        lambda *a: None)
    monkeypatch.setattr(transcribe_metal, "cached_model_path", lambda _s: None)
    monkeypatch.setattr(transcribe_metal, "model_path",
                        lambda _s: events.append("download") or "m.bin")

    def watcher(approx_mb, cache_dir=None):
        events.append(("watch", approx_mb, cache_dir))
        return lambda: events.append("unwatch")

    monkeypatch.setattr(pipe, "_start_download_watcher", watcher)

    def no_worker(_path):
        raise transcribe_metal.MetalError("Whisper worker exited with status 1")

    monkeypatch.setattr(transcribe_metal, "MetalModel", no_worker)
    assert pipe._transcribe_metal(["a.wav"]) is None
    assert events == [("watch", 75, transcribe_metal.cache_dir),
                      "download", "unwatch"]
