"""PAD-2729: the film and the callouts of a draft are heard on the graphics card, over the workers' real pipes.

No card is used: stand-in packages on the worker's PYTHONPATH play the speech model.
"""
import os
import sys
from textwrap import dedent
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from pinball_decryptor.core import line_draft as ld, transcribe, transcribe_metal, voice_groups

RATE = ld.RATE


@pytest.fixture
def modules(tmp_path, monkeypatch):
    folder = tmp_path / "modules"
    folder.mkdir()
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        [str(folder), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    return folder


@pytest.fixture
def cuda(modules, monkeypatch):
    """A card that hears " one" and " two." in every sound, and breaks in one whose first sample is 666."""
    (modules / "faster_whisper").mkdir()
    (modules / "ctranslate2.py").write_text(dedent('''
        import os
        def get_cuda_device_count():
            return int(os.getenv("FAKE_CARDS", "1"))
        def get_supported_compute_types(device, index):
            return {"int8_float16"}
    '''), encoding="utf-8")
    (modules / "faster_whisper" / "__init__.py").write_text(dedent('''
        import time
        from types import SimpleNamespace as N
        class WhisperModel:
            def __init__(self, path, *, device, device_index, compute_type):
                assert (path, device) == ("cached-model", "cuda")
                self.feature_extractor = N(sampling_rate=16000)
            def transcribe(self, audio, **how):
                """One window: the run at the start, and what a stuck one is heard as the second time."""
                if "word_timestamps" not in how:
                    return iter(()), N(duration=1.0)
                assert how == {"language": "en", "beam_size": 1, "word_timestamps": True,
                               "condition_on_previous_text": False}
                return iter([said(0, 0.5, (0.1, 0.4, " again", 0.7)), said(0.5, 1, (0.5, 0.9, " ha", 0.9), stuck=9)]), None
        def said(start, end, *words, stuck=1, noise=0.0, likely=-0.2):
            return N(start=start, end=end, compression_ratio=stuck, no_speech_prob=noise, avg_logprob=likely,
                     words=[N(start=a, end=b, word=w, probability=p) for a, b, w, p in words] or None)
        class BatchedInferencePipeline:
            def __init__(self, model):
                assert isinstance(model, WhisperModel)
            def transcribe(self, audio, **how):
                def segments():
                    assert how.pop("batch_size") > 1
                    windows = how.pop("clip_timestamps", None)
                    assert how.pop("vad_filter") is (windows is None)
                    assert windows is not None or how.pop("vad_parameters") == {"min_silence_duration_ms": 250}
                    assert how == {"language": "en", "beam_size": 1, "condition_on_previous_text": False,
                                   "word_timestamps": True}
                    if windows is not None:
                        for w in windows:
                            yield said(w["start"], w["end"], (w["start"], w["end"], " %.1f-%.1f" % (w["start"], w["end"]), 0.9))
                        return
                    yield said(0, 0.5, (0.1, 0.5, " one", 0.9))
                    if audio[0] == 666:
                        raise RuntimeError("CUDA failed during inference")
                    if audio[0] == 999:
                        time.sleep(60)
                    if audio[0] == 555:
                        yield said(10.0, 11.0, (10.0, 11.0, " ha ha ha ha", 0.9), stuck=9)
                        yield said(11.0, 12.0, (11.0, 12.0, " thank you", 0.9), noise=0.9, likely=-1.5)
                    yield said(0.5, 0.7)
                    yield said(0.7, 1.0, (0.6, 1.0, " two.", 0.8))
                return segments(), N(duration=1.0)
    '''), encoding="utf-8")
    (modules / "faster_whisper" / "vad.py").write_text(dedent('''
        from types import SimpleNamespace as VadOptions
        def get_speech_timestamps(audio, options):
            """Talk where the samples are not 0; the pieces are a tenth of a second wider, as the real ones are."""
            assert vars(options) == {"min_silence_duration_ms": 250}
            on, out = [i for i in range(0, len(audio), 1600) if audio[i]], []
            for i in on:
                if out and i <= out[-1]["end"]:
                    out[-1]["end"] = i + 3200
                else:
                    out.append({"start": max(0, i - 1600), "end": i + 3200})
            return out
    '''), encoding="utf-8")
    (modules / "faster_whisper" / "audio.py").write_text(dedent('''
        import wave, numpy
        def decode_audio(path, sampling_rate):
            with wave.open(path) as w:
                assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
                return numpy.frombuffer(w.readframes(w.getnframes()), "<i2")
    '''), encoding="utf-8")
    monkeypatch.setattr(ld, "why_not", lambda: "")
    monkeypatch.setattr(transcribe_metal, "available", lambda _size: False)
    monkeypatch.setattr(transcribe, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(transcribe.TranscribePipeline, "_resolve_model_dir", lambda self: "cached-model")
    loads = []

    def cpu(self):
        loads.append(1)
        word = SimpleNamespace(start=0.2, end=0.9, word=" processor", probability=0.7)
        return SimpleNamespace(transcribe=lambda samples, **how: (
            iter([SimpleNamespace(end=1.0, words=[word])]), None))
    monkeypatch.setattr(transcribe.TranscribePipeline, "_load_model", cpu)
    return loads


def _sound(first=0):
    x = np.zeros(RATE, "<i2")
    x[0] = first
    return x


ON_CARD = [(0.1, 0.5, " one", 0.9), (0.6, 1.0, " two.", 0.8)]
ON_CPU = [(0.2, 0.9, " processor", 0.7)]


def test_every_sound_is_heard_by_one_worker_with_a_time_for_each_word(cuda):
    logs, far = [], []
    with ld.Ears(log=lambda *a: logs.append(a)) as ears:
        assert ears.words(_sound(), far.append) == ON_CARD
        worker = ears._card.process
        assert ears.words(_sound()) == ON_CARD and ears._card.process is worker
    assert worker.poll() == 0 and far == [0.5, 0.7, 1.0] and not cuda
    assert sum("NVIDIA CUDA device 0" in a[0] for a in logs) == 1


def test_a_card_that_breaks_leaves_the_rest_to_the_processor(cuda):
    logs = []
    with ld.Ears(log=lambda *a: logs.append(a)) as ears:
        assert ears.words(_sound()) == ON_CARD
        assert ears.words(_sound(666)) == ON_CPU           # from its start: no word of the card's is left in it
        assert ears.words(_sound()) == ON_CPU and ears._card is None
    assert cuda == [1]
    assert any("CUDA failed during inference" in a[0] and "Continuing on the processor" in a[0] for a in logs)


def test_without_a_card_the_processor_hears_it_as_before(cuda, monkeypatch):
    monkeypatch.setenv("FAKE_CARDS", "0")
    logs = []
    with ld.Ears(log=lambda *a: logs.append(a)) as ears:
        assert ears.words(_sound()) == ON_CPU and ears.words(_sound()) == ON_CPU
    assert cuda == [1] and sum("Using CPU" in a[0] for a in logs) == 1      # the card is tried once


def test_cancel_ends_the_worker(cuda):
    stop = []
    with pytest.raises(ld.Cancelled):
        with ld.Ears(cancelled=lambda: bool(stop)) as ears:
            ears.words(_sound(), lambda v: stop.append(1))      # asked for while the first words come
    ears = ld.Ears()
    with ears:
        heard = ears._ready(lambda loader: loader.open_for_words())
        ears._card = heard
        folder = ld.pad_temp.mkdtemp(prefix="pad-hear-")
        ld._write(os.path.join(folder, "a.wav"), _sound(999))
        next(heard.hear(os.path.join(folder, "a.wav"), **ld.Ears.HOW))
    assert heard.process.poll() is not None                 # though it was in the middle of a sound
    ld.shutil.rmtree(folder)
    assert not cuda


def test_the_film_and_the_callouts_share_the_ears(cuda, tmp_path, monkeypatch):
    """hear() and callout_words() take what the card says, and it is kept."""
    monkeypatch.setenv("PAD_DRAFT_CACHE", str(tmp_path / "kept"))
    film = tmp_path / "film.mkv"
    film.write_bytes(b"x")
    monkeypatch.setattr(ld, "track_of", lambda p: {"n": 0, "lang": "eng", "centre": False})
    monkeypatch.setattr(ld, "sound", lambda *a: np.zeros(2 * RATE, "<i2"))
    monkeypatch.setattr(ld, "_prints", lambda *a: None)
    monkeypatch.setattr(ld, "_read", lambda args, cancelled, put: put(np.full(RATE, 5, "<i2").tobytes()))
    with ld.Ears() as ears:
        assert [s[2] for s in ld.hear(str(film), 2.0, ears)["lines"]] == ["one two."]
        assert ld.callout_words([str(film)], ears) == [("0.0-1.0", 0.9)]
    monkeypatch.setattr(ld.Ears, "words", lambda *a: pytest.fail("heard again"))
    assert ld.hear(str(film), 2.0, ld.Ears())["lines"] and ld.callout_words([str(film)], ld.Ears())


def test_the_voices_are_told_apart_by_the_real_code(monkeypatch):
    """PAD-2729: a missing import made every film's voices fail, and every test had a stand-in for _prints."""
    closed = []

    class Listener:
        def each(self, paths):
            for i, path in enumerate(paths):
                assert os.path.getsize(path) > 44
                yield i, "print %d" % i

        def close(self):
            closed.append(1)
    monkeypatch.setattr(voice_groups, "why_not", lambda: "")
    monkeypatch.setattr(voice_groups, "missing", lambda: [])
    monkeypatch.setattr(voice_groups, "Listener", Listener)
    lines = [[0.0, 1.5, "a"], [1.6, 1.9, "b"], [2.0, 3.5, "c"]]
    got = ld._prints(lines, np.zeros(4 * RATE, "<i2"), lambda: False, lambda v: None, lambda text: None)
    assert got == ["print 0", None, "print 1"] and closed


def test_the_download_is_the_one_this_computer_needs(monkeypatch):
    monkeypatch.setattr(voice_groups, "missing", lambda: [])
    monkeypatch.setattr(transcribe, "whisper_model_cached", lambda size: True)
    monkeypatch.setattr(transcribe_metal, "available", lambda size: True)
    monkeypatch.setattr(transcribe_metal, "cached_model_path", lambda size: None)
    assert ld.download_size() == 500 * 1000000
    monkeypatch.setattr(transcribe_metal, "available", lambda size: False)
    assert ld.download_size() == 0


# ------------------------------------------------------------ Apple chips
METAL = dedent('''
    import faster_whisper.vad as _vad
    from types import SimpleNamespace as N
    _vad.get_speech_timestamps = lambda audio, *_a, **_k: [
        {"start": 16000, "end": 48000}, {"start": 80000, "end": 112000}]
    WHISPER_SAMPLING_GREEDY, WHISPER_SAMPLE_RATE = 0, 16000
    whisper_alignment_heads_preset = N(WHISPER_AHEADS_SMALL_EN="small heads")
    _log = None
    # text, where it ends (1/100 s of the joined speech), how sure: a stop ends where the next word starts
    SAID = [[(b"[_BEG_]", -1, 1), (b" Caf", 20, .9), (b"\\xc3", 30, .7), (b"\\xa9", 40, .8), (b".", 100, .5)],
            [(b" Yes", 150, 1), (b",", 210, 1), (b" sir", 260, .5)]]
    def whisper_context_default_params():
        return N(flash_attn=True, dtw_token_timestamps=False)
    def whisper_full_default_params(_strategy):
        return N()
    def whisper_log_set(cb):
        global _log
        _log = cb
    def whisper_init_from_file_with_params(path, p):
        assert p.use_gpu and p.dtw_token_timestamps and not p.flash_attn and p.dtw_aheads_preset == "small heads"
        _log(2, "whisper_init_state: compute buffer (decode) = 1 MB")
        _log(2, "whisper_backend_init_gpu: using MTL0 backend")
        return object()
    def whisper_full(ctx, params, pcm, n):
        assert n == 64000
        return 0
    def whisper_full_n_segments(ctx):
        return len(SAID)
    def whisper_full_n_tokens(ctx, i):
        return len(SAID[i])
    def whisper_token_eot(ctx):
        return 50256
    def whisper_full_get_token_data(ctx, i, k):
        text, ends, p = SAID[i][k]
        return N(id=60000 if text.startswith(b"[_") else i * 100 + k, t_dtw=ends, p=p)
    def whisper_token_to_bytes(ctx, token):
        return SAID[token // 100][token % 100][0]
    def whisper_free(ctx):
        pass
''')


def test_an_apple_chip_gives_every_word_its_time_in_the_film(modules, tmp_path, monkeypatch):
    pytest.importorskip("faster_whisper")
    (modules / "_pywhispercpp.py").write_text(METAL, encoding="utf-8")
    monkeypatch.setattr(transcribe_metal, "available", lambda _size: True)
    monkeypatch.setattr(transcribe_metal, "cached_model_path", lambda _size: str(tmp_path / "m.bin"))
    with ld.Ears() as ears:
        got = ears.words(np.zeros(8 * RATE, "<i2"))
    # 1 s of silence before the first two seconds of talk, 2 s more before the next two
    assert [(round(s, 2), round(e, 2), w, round(p, 3)) for s, e, w, p in got] == [
        (1.0, 1.4, " Café.", 0.725), (2.0, 2.5, " Yes,", 1.0), (5.1, 5.6, " sir", 0.5)]


def test_speech_is_given_to_whisper_cpp_a_window_at_a_time():
    speech = [{"start": a * 100, "end": a * 100 + n * 100} for a, n in ((0, 10), (20, 17), (40, 2), (50, 40), (95, 3))]
    got = transcribe_metal._chunks(speech, 100)
    assert [[p["start"] // 100 for p in some] for some in got] == [[0, 20], [40], [50], [95]]
    assert transcribe_metal._chunks([], 100) == []


def test_a_card_hears_each_callout_by_itself(cuda):
    x = np.zeros(6 * RATE, "<i2")
    x[int(0.5 * RATE):RATE] = 5                                 # two pieces of talk in the first sound
    x[int(1.5 * RATE):2 * RATE] = 5
    x[int(5.0 * RATE):6 * RATE] = 5                             # the third, up to its end; the second has none
    with ld.Ears() as ears:
        words = ears.words(x, apart=[(0.0, 2.0), (3.0, 4.0), (5.0, 6.0)])
        assert [w[2] for w in words] == [" 0.4-2.0", " 5.0-6.0"]
        assert ears.words(np.zeros(RATE, "<i2"), apart=[(0.0, 1.0)]) == []
    assert not cuda


def test_a_stuck_window_is_heard_again_and_noise_is_dropped(cuda):
    with ld.Ears() as ears:
        words = ears.words(_sound(555))
    assert [w[2] for w in words] == [" one", " again", " two."]
    assert words[1][:2] == pytest.approx((10.1, 10.4))
