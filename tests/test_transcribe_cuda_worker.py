"""Exercise CUDA selection and CPU fallback using the real worker pipes."""

import io
import os
import shlex
import sys
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import transcribe, transcribe_cuda, transcribe_worker


@pytest.fixture
def fake_cuda(tmp_path, monkeypatch):
    modules = tmp_path / "modules"
    whisper = modules / "faster_whisper"
    whisper.mkdir(parents=True)
    (modules / "ctranslate2.py").write_text(dedent('''
        import os

        def get_cuda_device_count():
            return 0 if os.getenv("FAKE_CUDA") == "absent" else 2

        def get_supported_compute_types(device, index):
            assert device == "cuda"
            if index == 0:
                raise RuntimeError("unsupported adapter")
            return {"int8_float32", "int8_float16", "float32"}
    '''), encoding="utf-8")
    (whisper / "__init__.py").write_text(dedent('''
        import os
        from types import SimpleNamespace

        class WhisperModel:
            def __init__(self, path, *, device, device_index, compute_type):
                assert path == "cached-model"
                assert (device, device_index, compute_type) == ("cuda", 1, "int8_float16")
                if os.getenv("FAKE_CUDA") == "missing-library":
                    raise RuntimeError("cuBLAS could not load")
                self.feature_extractor = SimpleNamespace(sampling_rate=16000)

            def transcribe(self, audio, **options):
                if not isinstance(audio, str):
                    # The start-up warm-up: one second of silence, no VAD.
                    assert len(audio) == 16000 and not options.get("vad_filter")

                    def warmup():
                        if os.getenv("FAKE_CUDA") == "first-inference":
                            raise RuntimeError("Library cublas64_12.dll is not found")
                        return iter(())

                    return warmup(), SimpleNamespace(duration=1.0)
                assert options["language"] == "en" and options["vad_filter"]
                assert options["vad_parameters"] == {"min_silence_duration_ms": 250}

                def segments():
                    if audio == "idx0003.wav":
                        raise RuntimeError("CUDA failed during inference")
                    yield SimpleNamespace(text="gpu")

                return segments(), SimpleNamespace(duration=0.5)
    '''), encoding="utf-8")
    (whisper / "audio.py").write_text(dedent('''
        from pathlib import Path

        def decode_audio(path, sampling_rate):
            assert sampling_rate == 16000
            if path.endswith("idx0002.wav"):
                raise ValueError("invalid WAV")
            return Path(path).name
    '''), encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        [str(modules), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]))
    monkeypatch.setattr(sys, "frozen", False, raising=False)


@pytest.mark.parametrize("failure", ["absent", "missing-library", "first-inference"])
def test_windows_run_falls_back_to_cpu_on_startup(tmp_path, monkeypatch, fake_cuda,
                                                  failure):
    monkeypatch.setenv("FAKE_CUDA", failure)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=object))
    monkeypatch.setattr(transcribe, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(transcribe.transcribe_metal, "available", lambda _size: False)
    (tmp_path / "idx0001.wav").touch()
    logs, done = [], []
    pipe = transcribe.TranscribePipeline(
        str(tmp_path), lambda *a: logs.append(a), lambda *a: None,
        lambda *a: None, lambda *a: done.append(a))
    monkeypatch.setattr(pipe, "_resolve_model_dir", lambda: "cached-model")

    def transcribe_on_cpu(wavs):
        assert len(wavs) == 1
        return [("idx0001.wav", "speech", "cpu")], transcribe._new_counts()

    monkeypatch.setattr(pipe, "_transcribe_serial", transcribe_on_cpu)
    pipe.run()
    assert done and done[0][0], done
    assert any("NVIDIA CUDA transcription unavailable" in text for text, _ in logs)
    assert "speech,cpu" in (tmp_path / "callouts.csv").read_text()


def test_cuda_worker_keeps_good_rows_and_retries_failed_inference(tmp_path,
                                                               monkeypatch,
                                                               fake_cuda):
    wavs = [str(tmp_path / f"idx{i:04}.wav") for i in range(1, 5)]
    cpu_calls, logs = [], []
    pipe = transcribe.TranscribePipeline(
        str(tmp_path), lambda *a: logs.append(a), lambda *a: None,
        lambda *a: None, lambda *a: None)
    monkeypatch.setattr(pipe, "_resolve_model_dir", lambda: "cached-model")

    def transcribe_on_cpu(path, **_options):
        cpu_calls.append(path)
        return [SimpleNamespace(text="cpu")], SimpleNamespace(duration=0.5)

    monkeypatch.setattr(pipe, "_load_cpu_model",
                        lambda: SimpleNamespace(transcribe=transcribe_on_cpu))
    rows, counts = pipe._transcribe_cuda(wavs)
    assert [(kind, text) for _, kind, text in rows] == [
        ("speech", "gpu"), ("error", ""), ("speech", "cpu"), ("speech", "cpu")]
    assert counts["speech"] == 3 and counts["error"] == 1
    assert cpu_calls == wavs[2:]
    assert any("NVIDIA CUDA device 1, int8_float16" in text for text, _ in logs)
    assert any("Continuing on CPU" in text for text, _ in logs)


def test_windows_worker_uses_embedded_console_python_without_a_window(monkeypatch):
    pythonw = os.path.join("app", "python", "pythonw.exe")
    monkeypatch.setattr(transcribe_worker, "sys",
                        SimpleNamespace(platform="win32", executable=pythonw))
    monkeypatch.setattr(transcribe_worker.subprocess, "CREATE_NO_WINDOW", 0x08000000,
                        raising=False)
    calls = []

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO('{"ready":true}\n'),
                               wait=lambda **_kwargs: 0)

    monkeypatch.setattr(transcribe_worker.subprocess, "Popen", popen)
    model = transcribe_cuda.open_worker()
    model.close()
    command, options = calls[0]
    assert command == [os.path.join("app", "python", "python.exe"), "-m",
                       "pinball_decryptor.core.transcribe_cuda", "--whisper-cuda-worker"]
    assert options["creationflags"] == 0x08000000


@pytest.mark.skipif(os.name == "nt", reason="uses a Linux-style executable shim")
@pytest.mark.parametrize("device", ["available", "absent"])
def test_frozen_linux_dispatch_uses_cuda_or_cpu(tmp_path, monkeypatch, fake_cuda,
                                               device):
    # Stand in for the AppImage's bootloader while exercising its real entry
    # point, the worker pipes, and the pipeline's platform selection.
    root = Path(__file__).resolve().parents[1]
    launcher = tmp_path / "pinball-decryptor"
    launcher.write_text(f'#!/bin/sh\ncd {shlex.quote(str(root))}\n'
                        f'exec {shlex.quote(sys.executable)} -m installer.pyinstaller_entry "$@"\n')
    launcher.chmod(0o755)
    monkeypatch.setattr(transcribe_worker, "sys", SimpleNamespace(
        platform="linux", executable=str(launcher), frozen=True))
    monkeypatch.setattr(transcribe, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(transcribe.transcribe_metal, "available", lambda _: False)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=object))
    monkeypatch.setenv("FAKE_CUDA", device)
    (tmp_path / "idx0001.wav").touch()
    logs, done, cpu_calls = [], [], []
    pipe = transcribe.TranscribePipeline(
        str(tmp_path), lambda text, level: logs.append(text), lambda *a: None,
        lambda *a: None, lambda *a: done.append(a))
    monkeypatch.setattr(pipe, "_resolve_model_dir", lambda: "cached-model")

    def transcribe_on_cpu(wavs):
        cpu_calls.extend(wavs)
        counts = transcribe._new_counts()
        counts["speech"] = 1
        return [("idx0001.wav", "speech", "cpu")], counts

    monkeypatch.setattr(pipe, "_transcribe_serial", transcribe_on_cpu)
    pipe.run()
    assert done and done[0][0], (done, logs)
    output = (tmp_path / "callouts.csv").read_text()
    if device == "available":
        assert not cpu_calls and "speech,gpu" in output
        assert any("NVIDIA CUDA device 1" in log for log in logs)
    else:
        assert len(cpu_calls) == 1 and "speech,cpu" in output
        assert any("NVIDIA CUDA transcription unavailable" in log for log in logs)
