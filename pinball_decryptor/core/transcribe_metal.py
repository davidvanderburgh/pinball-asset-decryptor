"""Run one Metal Whisper model per transcription run on Apple Silicon."""

import importlib.util
import json
import os
import platform
import subprocess
import sys
from types import SimpleNamespace


MODEL_SIZES = frozenset({"tiny.en", "small.en", "medium.en"})
CACHE_FOLDER = "pad-whisper-metal"
_MODEL_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
WORKER_FLAG = "--whisper-metal-worker"


def available(model_size):
    return (model_size in MODEL_SIZES and sys.platform == "darwin"
            and platform.machine() == "arm64"
            and importlib.util.find_spec("_pywhispercpp") is not None)


def cache_dir():
    from huggingface_hub.constants import HF_HUB_CACHE
    return os.path.join(HF_HUB_CACHE, CACHE_FOLDER)


def model_path(model_size, *, local_only=False):
    from huggingface_hub import hf_hub_download
    return hf_hub_download(
        "ggerganov/whisper.cpp", f"ggml-{model_size}.bin",
        revision=_MODEL_REVISION, cache_dir=cache_dir(),
        local_files_only=local_only)


def cached_model_path(model_size):
    try:
        return model_path(model_size, local_only=True)
    except (OSError, ValueError):
        return None


class MetalError(RuntimeError):
    """The worker failed to start or can no longer run inference."""


class MetalModel:
    """Keep the GPU model loaded across clips, outside PAD's GUI process."""

    def __init__(self, path):
        command = [sys.executable]
        cwd = None
        if not getattr(sys, "frozen", False):
            command += ["-m", "pinball_decryptor.core.transcribe_metal"]
            # `-m` finds the package from the working folder: run from the
            # checkout that holds it, whatever folder PAD was started from.
            cwd = os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))
        self.process = subprocess.Popen(
            [*command, WORKER_FLAG, path], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=cwd)
        try:
            self._receive()
        except BaseException:
            self.close()
            raise

    def _receive(self):
        try:
            line = self.process.stdout.readline()
            if not line:
                status = self.process.wait()
                raise MetalError(f"Whisper worker exited with status {status}")
            reply = json.loads(line)
        except (OSError, ValueError) as exc:
            raise MetalError(f"Could not read from the Whisper worker: {exc}") from exc
        if "fatal" in reply:
            raise MetalError(reply["fatal"])
        return reply

    def transcribe(self, path, *, vad_parameters, **_options):
        try:
            self.process.stdin.write(json.dumps([path, vad_parameters]) + "\n")
            self.process.stdin.flush()
        except OSError as exc:
            raise MetalError(f"Could not send audio to the Whisper worker: {exc}") from exc
        reply = self._receive()
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return ([SimpleNamespace(text=text) for text in reply["segments"]],
                SimpleNamespace(duration=reply["duration"]))

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.process.stdout.close()


def _load_whisper(path, whisper):
    context_params = whisper.whisper_context_default_params()
    context_params.use_gpu = True
    messages = []
    whisper.whisper_log_set(lambda _level, message: messages.append(message))
    try:
        context = whisper.whisper_init_from_file_with_params(path, context_params)
    finally:
        whisper.whisper_log_set(None)

    # The pinned binding wraps even a null context. Check the native init
    # messages for both successful state allocation and Metal selection.
    if not (any("whisper_init_state: compute buffer (decode)" in m for m in messages)
            and any("whisper_backend_init_gpu: using MTL" in m for m in messages)
            and not any("whisper_backend_init_gpu: failed" in m for m in messages)):
        whisper.whisper_free(context)
        raise MetalError("Whisper could not initialize its model on Metal")
    return context


def worker_main(path):
    """Speak newline-delimited JSON over the parent's private pipes."""
    def send(**reply):
        print(json.dumps(reply), flush=True)

    try:
        import _pywhispercpp as whisper
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        from .transcribe import _patch_faster_whisper_av

        _patch_faster_whisper_av()
        params = whisper.whisper_full_default_params(whisper.WHISPER_SAMPLING_GREEDY)
        params.language = "en"
        params.no_context = True
        params.greedy = {"best_of": 1}
        params.print_progress = params.print_realtime = params.print_timestamps = False
        context = _load_whisper(path, whisper)
    except Exception as exc:
        send(fatal=str(exc))
        return 1

    rate = whisper.WHISPER_SAMPLE_RATE
    try:
        send(ready=True)
        for line in sys.stdin:
            try:
                audio_path, vad_parameters = json.loads(line)
                audio = decode_audio(audio_path, sampling_rate=rate)
                speech = get_speech_timestamps(audio, VadOptions(**vad_parameters))
            except Exception as exc:
                send(error=str(exc))
                continue
            segments = []
            if speech:
                pcm = np.concatenate([audio[s["start"]:s["end"]] for s in speech])
                result = whisper.whisper_full(context, params, pcm, pcm.size)
                if result != 0:
                    raise MetalError(f"Metal inference failed with status {result}")
                segments = [whisper.whisper_full_get_segment_text(context, i)
                            .decode("utf-8", errors="replace")
                            for i in range(whisper.whisper_full_n_segments(context))]
            send(segments=segments, duration=audio.size / rate)
    except Exception as exc:
        send(fatal=str(exc))
        return 1
    finally:
        whisper.whisper_free(context)
    return 0


if __name__ == "__main__":
    sys.exit(worker_main(sys.argv[2]))
