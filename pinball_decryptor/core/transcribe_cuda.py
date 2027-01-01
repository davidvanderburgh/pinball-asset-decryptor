"""Run faster-whisper on CUDA outside the app process."""

import json
import sys
from types import SimpleNamespace

from .transcribe_worker import WhisperWorker, WhisperWorkerError, send_reply


AT_ONCE = 16                    # windows heard together
WINDOW = 30.0                   # seconds of sound in one, as the model is made for
STUCK = 2.4                     # words that pack this small are the model repeating itself
NOISE, UNSURE = 0.6, -1.0       # so likely no talk, and its words so unlikely: not talk (as the model has it on a processor)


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


def _windows(speech, apart, rate):
    """``[(start, end)]`` in seconds: where the talk of each of the sounds *apart* is, by the pieces of *speech*."""
    out = []
    for first, last in apart:
        talk = [(max(p["start"] / rate, first), min(p["end"] / rate, last)) for p in speech
                if p["start"] / rate < last and p["end"] / rate > first]
        if talk:
            out.append((talk[0][0], min(talk[-1][1], talk[0][0] + WINDOW)))
    return out


def _unstuck(model, audio, segments, options, rate):
    """The *segments* that are talk, each in which the model got stuck heard again by itself: it then tries other ways to hear it."""
    for segment in segments:
        if segment.no_speech_prob > NOISE and segment.avg_logprob < UNSURE:
            continue
        if segment.compression_ratio <= STUCK:
            yield segment
            continue
        start = segment.start
        again, _info = model.transcribe(
            audio[int(start * rate):int(segment.end * rate)], word_timestamps=True, language=options["language"],
            beam_size=options["beam_size"], condition_on_previous_text=False)
        for s in again:
            if s.compression_ratio <= STUCK:
                yield SimpleNamespace(end=start + s.end, words=[SimpleNamespace(
                    start=start + w.start, end=start + w.end, word=w.word, probability=w.probability)
                    for w in s.words or ()])


def _hear(model, audio, options, apart=()):
    """Answer a ``WhisperWorker.hear``: a reply for each segment as it is worked out, then the end of them.
    ``AT_ONCE`` windows are heard together, as one at a time leaves the card mostly idle.  Each of the sounds *apart*
    has one to itself, as the model can skip a sound that follows another."""
    from faster_whisper import BatchedInferencePipeline
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    rate, options = model.feature_extractor.sampling_rate, dict(options)
    if apart:
        windows = _windows(get_speech_timestamps(audio, VadOptions(**options.pop("vad_parameters"))), apart, rate)
        if not windows:
            send_reply(done=True)
            return
        options.update(vad_filter=False, clip_timestamps=[{"start": a, "end": b} for a, b in windows])
    segments, _info = BatchedInferencePipeline(model).transcribe(
        audio, word_timestamps=True, batch_size=AT_ONCE, **options)
    for segment in _unstuck(model, audio, segments, options, rate):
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
                _hear(model, audio, options, request.get("apart") or ())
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
