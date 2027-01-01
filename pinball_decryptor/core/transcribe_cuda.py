"""Run faster-whisper on CUDA outside the app process."""

import json
import sys

from .transcribe_worker import WhisperWorker, WhisperWorkerError, send_reply


def open_worker():
    return WhisperWorker(__name__, "--whisper-cuda-worker")


def _select_device(ctranslate2):
    preferred = ("int8_float16", "int8_float32", "float16", "float32")
    for index in range(ctranslate2.get_cuda_device_count()):
        try:
            types = ctranslate2.get_supported_compute_types("cuda", index)
        except (RuntimeError, ValueError):
            continue
        for compute_type in preferred:
            if compute_type in types:
                return index, compute_type
    raise WhisperWorkerError("No compatible CUDA device is available")


def _hear(model, audio, options):
    """Answer a ``WhisperWorker.hear``: a reply for each segment as it is worked out, then the end of them."""
    segments, _info = model.transcribe(audio, word_timestamps=True, **options)
    for segment in segments:
        send_reply(end=float(segment.end), words=[
            (float(w.start), float(w.end), w.word, float(w.probability)) for w in segment.words or ()])
    send_reply(done=True)


def worker_main():
    try:
        import ctranslate2
        import numpy
        from faster_whisper import WhisperModel
        from faster_whisper.audio import decode_audio
        from .transcribe import _patch_faster_whisper_av

        index, compute_type = _select_device(ctranslate2)
        _patch_faster_whisper_av()
        send_reply(ready=True)
        line = sys.stdin.readline()
        if not line:
            return 0
        model = WhisperModel(json.loads(line)["model"], device="cuda",
                             device_index=index, compute_type=compute_type)
        # CTranslate2 loads cuBLAS and cuDNN on the first inference, not with
        # the model. Run one on a second of silence now, so a missing runtime
        # fails at start-up and the run takes the usual CPU route (the
        # parallel pool on a big job) rather than finishing on one CPU model.
        segments, _info = model.transcribe(
            numpy.zeros(model.feature_extractor.sampling_rate, dtype=numpy.float32),
            language="en", beam_size=1, without_timestamps=True)
        list(segments)
        send_reply(device_index=index, compute_type=compute_type)

        for line in sys.stdin:
            request = json.loads(line)
            hear = isinstance(request, dict)
            path, options = (request["hear"], request["options"]) if hear else request
            try:
                audio = decode_audio(path, sampling_rate=model.feature_extractor.sampling_rate)
            except Exception as exc:
                # A bad WAV should not switch the remaining clips to the CPU.
                send_reply(error=str(exc))
                continue
            if hear:
                _hear(model, audio, options)
                continue
            segments, info = model.transcribe(audio, **options)
            # The generator can fail after transcribe() returns, e.g. when
            # CTranslate2 loads cuBLAS on the first inference.
            send_reply(segments=[segment.text for segment in segments],
                       duration=info.duration)
    except Exception as exc:
        send_reply(fatal=str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(worker_main())
