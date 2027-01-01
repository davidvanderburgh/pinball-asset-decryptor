"""Run one Metal Whisper model per transcription run on Apple Silicon."""

import importlib.util
import json
import os
import platform
import re
import sys

from .transcribe_worker import WhisperWorker, WhisperWorkerError, send_reply


MODEL_SIZES = frozenset({"tiny.en", "small.en", "medium.en"})
CACHE_FOLDER = "pad-whisper-metal"
_MODEL_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
WORKER_FLAG = "--whisper-metal-worker"
# Seconds of speech given to whisper_full at a time, ending where a speaker
# pauses. It listens in windows of 30 s, and given more than one it can skip
# the rest of a window: 45 s of talk went missing from 4 minutes of a film.
CHUNK = 28.0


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


class MetalError(WhisperWorkerError):
    pass


class MetalModel(WhisperWorker):
    """Keep the GPU model loaded across clips, outside PAD's GUI process."""

    error_type = MetalError

    def __init__(self, path, words_of=""):
        """*words_of*: the size of the model, for one that :meth:`hear` is asked of. Word times make it slower."""
        super().__init__("pinball_decryptor.core.transcribe_metal", WORKER_FLAG, path,
                         *([words_of] if words_of else []))


def _context_params(whisper, words_of):
    params = whisper.whisper_context_default_params()
    params.use_gpu = True
    if words_of:
        params.dtw_token_timestamps = True
        params.dtw_aheads_preset = getattr(
            whisper.whisper_alignment_heads_preset,
            "WHISPER_AHEADS_" + words_of.upper().replace(".", "_"))
        params.flash_attn = False       # whisper.cpp drops the word times with it
    return params


def _load_whisper(path, whisper, words_of=""):
    context_params = _context_params(whisper, words_of)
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


def _words(whisper, context):
    """``[(start, end, word, how sure)]`` of what whisper_full just heard.

    ``t_dtw`` is where a token ENDS. A full stop or comma ends where the next
    word starts, so it says where that one begins, not where its own word ends.
    """
    out, last = [], 0.0
    for i in range(whisper.whisper_full_n_segments(context)):
        words = []
        for k in range(whisper.whisper_full_n_tokens(context, i)):
            token = whisper.whisper_full_get_token_data(context, i, k)
            if token.id >= whisper.whisper_token_eot(context):
                continue
            text = whisper.whisper_token_to_bytes(context, token.id)    # may be half a character
            ends = max(last, token.t_dtw / 100)         # -1 where it has none
            if not words or text.startswith(b" "):
                words.append([last, ends, text, [token.p]])
            else:
                if re.search(rb"[\w\x80-\xff]", text):     # letters, or part of one with an accent
                    words[-1][1] = ends
                words[-1][2] += text
                words[-1][3].append(token.p)
            last = ends
        out += [(start, end, text.decode("utf-8", "replace"), sum(p) / len(p))
                for start, end, text, p in words]
    return out


def _chunks(speech, rate):
    """The pieces of *speech* in groups of at most ``CHUNK`` seconds; a longer piece is alone."""
    out, size = [], 0
    for piece in speech:
        long = piece["end"] - piece["start"]
        if not out or size + long > CHUNK * rate:
            out.append([])
            size = 0
        out[-1].append(piece)
        size += long
    return out


def _run(whisper, context, params, audio, some):
    import numpy as np
    pcm = np.concatenate([audio[s["start"]:s["end"]] for s in some])
    result = whisper.whisper_full(context, params, pcm, pcm.size)
    if result != 0:
        raise MetalError(f"Metal inference failed with status {result}")


def _hear(whisper, context, params, audio, speech):
    """Yield ``(seconds heard so far, words)`` of *audio*, its times those of the whole of it."""
    from faster_whisper.vad import SpeechTimestampsMap

    rate = whisper.WHISPER_SAMPLE_RATE
    for some in _chunks(speech, rate):
        _run(whisper, context, params, audio, some)
        times, words = SpeechTimestampsMap(some, rate), []
        for start, end, text, sure in _words(whisper, context):
            # Both ends belong to the piece of speech its middle is in.
            k = times.get_chunk_index((start + end) / 2)
            first, last = some[k]["start"] / rate, some[k]["end"] / rate
            start = min(max(times.get_original_time(start, k), first), last)
            end = min(max(times.get_original_time(end, k), start), last)
            words.append((start, end, text, sure))
        yield some[-1]["end"] / rate, words


def worker_main(path, words_of=""):
    """Speak newline-delimited JSON over the parent's private pipes."""
    try:
        import _pywhispercpp as whisper
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        from .transcribe import _patch_faster_whisper_av

        _patch_faster_whisper_av()
        params = whisper.whisper_full_default_params(whisper.WHISPER_SAMPLING_GREEDY)
        params.language = "en"
        params.no_context = True
        params.greedy = {"best_of": 1}
        params.print_progress = params.print_realtime = params.print_timestamps = False
        context = _load_whisper(path, whisper, words_of)
    except Exception as exc:
        send_reply(fatal=str(exc))
        return 1

    rate = whisper.WHISPER_SAMPLE_RATE
    try:
        send_reply(ready=True)
        for line in sys.stdin:
            try:
                request = json.loads(line)
                hear = isinstance(request, dict)
                audio_path, options = (request["hear"], request["options"]) if hear else request
                vad_parameters = options["vad_parameters"]
                audio = decode_audio(audio_path, sampling_rate=rate)
                speech = get_speech_timestamps(audio, VadOptions(**vad_parameters))
            except Exception as exc:
                send_reply(error=str(exc))
                continue
            if hear:
                for end, words in _hear(whisper, context, params, audio, speech):
                    send_reply(end=end, words=words)
                send_reply(done=True)
                continue
            segments = []
            for some in _chunks(speech, rate):
                _run(whisper, context, params, audio, some)
                segments += [whisper.whisper_full_get_segment_text(context, i)
                             .decode("utf-8", errors="replace")
                             for i in range(whisper.whisper_full_n_segments(context))]
            send_reply(segments=segments, duration=audio.size / rate)
    except Exception as exc:
        send_reply(fatal=str(exc))
        return 1
    finally:
        whisper.whisper_free(context)
    return 0


if __name__ == "__main__":
    sys.exit(worker_main(*sys.argv[2:]))
