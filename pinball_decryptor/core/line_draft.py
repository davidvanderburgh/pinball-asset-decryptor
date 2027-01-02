"""PAD-2654 the callouts of a "Draft from a movie": a spoken line of the user's own film proposed for every callout.

The film's sound is listened to once with the speech model of Auto-name call-outs and cut into lines, a line ending at a
pause or at the end of a sentence.  The voices model of "Find voices" says which lines one speaker says.  A callout is
proposed lines of one speaker, about as long as itself, whose words are like its own where the film has such.  The lines
that are used get the film's music taken out from under them with "Split a song", all in one go.

The film and the callouts are heard on an NVIDIA card or an Apple chip where the computer has one, and on its processor
else; the voices are always told apart on the processor.  Nothing leaves the computer.  What was heard in a film is
kept, so a second draft of it is quick.
"""

import contextlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from concurrent.futures import ThreadPoolExecutor

from . import audio_balance, pad_temp, stem_split, video, voice_groups
from .checksums import FILM_LINES_DIR
from .film_draft import OTHERS, Cancelled, DraftError, FAIR, GOOD, WEAK, _ffmpeg, _name, _stamp, _touch, cache_dir

MODEL = "small.en"              # tiny.en is five times as quick, and gets too many words wrong
HEARD = 2                       # of what is kept of the callouts
FORMAT = 1                      # of what is kept of a film: a change of how it is heard makes it again
RATE = 16000                    # what both models listen at
PIECE = 600.0                   # seconds of film heard at a time: how much is in memory, and how soon Cancel works
GAP = 0.45                      # seconds without a word that end a line
SURE_WORDS = 0.35               # a line whose words are less sure than this (0 to 1) is noise
VOICE_LONG = 1.0                # seconds: a shorter line says too little about who speaks
VOICE_CUT, VOICE_JOIN = 0.62, 0.35  # looser than for callouts: a film's voices come with its music and its rooms
NEAR = 1.5                      # seconds: a short line between two of one voice, this near, is that voice's
LONGEST_RUN = 30.0              # seconds: no longer stretch of talk is proposed
RUN_GAP = 1.0                   # seconds: lines nearer than this can be used as one
OVER = 1.10                     # a line may be this much longer than its callout; it is then said that much faster
W_WORDS, W_ASK, W_CRY, W_USED = 1.8, 0.10, 0.05, 0.35
W_TORN = 0.25                   # for each end that is in the middle of a sentence
PAD = 0.5                       # seconds of film each side of a line while its music is taken out
CUT_RATE = 44100
PEAK = -1.0                     # dBFS: a line is not raised beyond this here; the build does the rest
LOST = 20.0                     # dB: a voice that comes out this much quieter was not found
CALLOUT_LONGEST = 20.0          # seconds of a callout that are listened to
SPEAKS = 0.4                    # how sure the words of a sound nobody has sorted must be (0 to 1) for it to be a callout
CUTTERS = 4


def offered(mfr):
    """Whether *mfr* has callouts to draft film lines for."""
    return mfr is not None and bool(mfr.capabilities.replace_audio and mfr.capabilities.replace_video
                                    and mfr.capabilities.transcribe)


def why_not():
    """Why no film can be listened to on this computer, or ""."""
    if all(importlib.util.find_spec(m) for m in ("faster_whisper", "numpy")):    # looked for only: it is slow to start
        return ""
    return ("Lines for the callouts need the Python package faster-whisper, which is not installed here. "
            "Install it with: pip install faster-whisper")


def download_size():
    """Bytes the first draft of callouts fetches, about."""
    from .transcribe import _MODEL_APPROX_MB, transcribe_metal, whisper_model_cached
    here = transcribe_metal.cached_model_path(MODEL) if transcribe_metal.available(MODEL) else whisper_model_cached(MODEL)
    out = 0 if here else _MODEL_APPROX_MB[MODEL] * 1000000
    try:
        return out + sum(p.size for p in voice_groups.missing())
    except Exception:                                           # noqa: BLE001 - only what the window says
        return out


# ------------------------------------------------------------ the film's sound
_STREAM = re.compile(r"^\s*Stream #\d+:\d+(?:\[\w+\])?(?:\((\w+)\))?: Audio: (.*)$")
_CENTRE = re.compile(r"\b(?:5\.0|5\.1|6\.0|6\.1|7\.0|7\.1)\b")


def parse_tracks(said):
    """``[{"n", "lang", "default", "comment", "centre"}]``: the sound tracks in what ffmpeg says about a file."""
    out, track = [], None
    for line in said.splitlines():
        m = _STREAM.match(line)
        if m:
            rest = m.group(2)
            track = {"n": len(out), "lang": (m.group(1) or "").lower(), "default": "(default)" in rest,
                     "comment": "(comment)" in rest or "(visual impaired)" in rest, "centre": bool(_CENTRE.search(rest))}
            out.append(track)
        elif re.match(r"^\s*Stream #", line):
            track = None
        elif track and re.match(r"^\s*title\s*:", line) and re.search(r"comment|descri", line, re.I):
            track["comment"] = True
    return out


def choose_track(tracks):
    """The one of :func:`parse_tracks` to listen to: English, then the film's own choice, never a commentary."""
    if not tracks:
        raise DraftError("This movie has no sound PAD can read, so it has no lines for the callouts.")
    return min(tracks, key=lambda t: (t["comment"], t["lang"] not in ("eng", "en"), not t["default"], t["n"]))


def track_of(path):
    """The sound track of the film *path* to listen to, see :func:`parse_tracks`."""
    got = subprocess.run([_ffmpeg(), "-hide_banner", "-nostdin", "-i", os.path.abspath(path)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=video._CREATE_FLAGS, timeout=60)
    return choose_track(parse_tracks(got.stderr.decode("utf-8", "replace")))


def _mix(track):
    """The filter for *track*: the middle speaker alone where it has one, as the talk is there and little else."""
    return "pan=mono|c0=FC," if track["centre"] else ""


def _read(args, cancelled, put):
    """Run ffmpeg and hand its samples to *put* as they come; its last words when it is over."""
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([_ffmpeg(), "-v", "error", "-nostdin"] + args, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=err, creationflags=video._CREATE_FLAGS)
        try:
            while True:
                if cancelled():
                    raise Cancelled()
                data = proc.stdout.read(1 << 18)
                if not data:
                    break
                put(data)
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdout.close()
            proc.wait()


def sound(path, track, cancelled=lambda: False, progress=lambda done: None, seconds=0.0):
    """The film's talk as 16 kHz samples (int16), sample 0 at the film's start."""
    import numpy as np
    for mix in dict.fromkeys((_mix(track), "")):
        out, n = [], [0]

        def put(data):
            out.append(data)
            n[0] += len(data)
            if seconds:
                progress(min(1.0, n[0] / 2 / RATE / seconds))
        # first_pts: a track that starts late keeps its times
        _read(["-i", os.path.abspath(path), "-map", "0:a:%d" % track["n"], "-vn", "-sn", "-af",
               mix + "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], cancelled, put)
        data = b"".join(out)
        x = np.frombuffer(data[:len(data) // 2 * 2], "<i2")
        if len(x) and int(np.abs(x[::7].astype(np.int32)).max()) > 300:
            break
        track["centre"] = False                                 # an empty middle speaker: the whole mix instead
    if len(x) < RATE:
        raise DraftError("This movie has no sound PAD can read, so it has no lines for the callouts.")
    return x


# ------------------------------------------------------------ hearing it
class Ears:
    """The speech model, loaded at the first sound: on the graphics card where that works, else on the processor.
    Use it in a ``with``, or :meth:`close` it, as on the card it is a program of its own."""

    HOW = {"language": "en", "vad_filter": True, "vad_parameters": {"min_silence_duration_ms": 250}, "beam_size": 1,
           "condition_on_previous_text": False}

    def __init__(self, tell=lambda text: None, log=lambda *a: None, cancelled=lambda: False):
        self._tell, self._log, self._cancelled, self._model = tell, log, cancelled, None
        self._card, self._on_card = None, True                  # the worker; whether the card is still to be tried

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        card, self._card = self._card, None
        if card is not None:
            card.close()

    def _loader(self):
        from . import transcribe
        why = why_not()
        if why:
            raise DraftError(why)
        ears = self

        class _Loader(transcribe.TranscribePipeline):
            cpu_threads = max(4, min(8, (os.cpu_count() or 8) // 2))

            def _check_cancel(self):
                if ears._cancelled():
                    raise Cancelled()

            def _log_line(self, key, text, level="info"):       # how far the download is
                ears._tell(text.strip())
        return _Loader("", lambda text, *a: self._log(text.strip(), *a), None, None, None, model_size=MODEL)

    def _ready(self, load):
        """What *load* makes of a loader, its failures told as the draft tells them."""
        from . import transcribe
        from .pipeline_base import PipelineError
        try:
            return load(self._loader())
        except PipelineError as e:
            raise DraftError(e.message) from e
        except ImportError as e:                                # there, but broken
            raise DraftError(transcribe.WHISPER_LOAD_HINT % e) from e

    def words(self, samples, progress=lambda done: None, apart=()):
        """``[(start, end, word, how sure)]`` of int16 *samples* at 16 kHz.  *apart*: the ``(start, end)`` of each
        sound in them, where they are many; a card that can hears each by itself."""
        import numpy as np
        if self._on_card and self._card is None and self._model is None:
            self._card = self._ready(lambda loader: loader.open_for_words())
            self._on_card = self._card is not None
        if self._card is not None:
            try:
                return self._card_words(samples, progress, apart)
            except (OSError, RuntimeError) as e:                # this sound again, on the processor; what was heard stays
                if self._cancelled():
                    raise Cancelled() from e
                self._log("The graphics card stopped listening (%s). Continuing on the processor." % e, "warning")
                self._on_card = False
                self.close()
        if self._model is None:
            self._model = self._ready(lambda loader: loader._load_model())
        out, total = [], len(samples) / RATE
        segments, _info = self._model.transcribe(
            samples.astype(np.float32) / 32768.0, word_timestamps=True, **self.HOW)
        for s in segments:                                      # each is worked out as it is asked for
            if self._cancelled():
                raise Cancelled()
            out += [(float(w.start), float(w.end), w.word, float(w.probability)) for w in s.words or ()]
            progress(min(1.0, s.end / total))
        return out

    def _card_words(self, samples, progress, apart):
        out, total = [], len(samples) / RATE
        folder = pad_temp.mkdtemp(prefix="pad-hear-")
        try:
            path = os.path.join(folder, "heard.wav")
            _write(path, samples)
            for end, words in self._card.hear(path, apart, **self.HOW):
                if self._cancelled():
                    raise Cancelled()
                out += words
                progress(min(1.0, end / total))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return out


def pieces(samples, long=PIECE):
    """``[(first, end)]``: the film in pieces of about *long* seconds, cut where it is quietest."""
    import numpy as np
    out, a, n = [], 0, len(samples)
    step, hop = int(long * RATE), RATE // 4
    while n - a > step * 1.25:
        look = samples[a + step - 30 * RATE:a + step].astype(np.float32)
        power = (look[:len(look) // hop * hop].reshape(-1, hop) ** 2).mean(1)
        b = a + step - 30 * RATE + int(np.argmin(power)) * hop + hop // 2
        out.append((a, b))
        a = b
    return out + [(a, n)]


def to_lines(words):
    """``[[start, end, text]]``: the *words* in lines, one ending at a pause or with a sentence.  What was only heard
    into the noise is left out: unsure words, and a line said over and over."""
    lines, now = [], []
    for w in words:
        if now and (w[0] - now[-1][1] > GAP or now[-1][2].strip().rstrip("\"'")[-1:] in tuple(".?!")):
            lines.append(now)
            now = []
        now.append(w)
    if now:
        lines.append(now)
    out, same = [], 0
    for line in lines:
        text = " ".join("".join(w[2] for w in line).split())
        if not re.search(r"\w", text) or sum(w[3] for w in line) / len(line) < SURE_WORDS or line[-1][1] <= line[0][0]:
            continue
        same = same + 1 if out and out[-1][2].lower() == text.lower() else 0
        if same >= 3:
            continue
        out.append([line[0][0], line[-1][1], text])
    return out


def snap(lines, samples):
    """Move the ends of *lines* to the quietest moment close by, so that no word is cut and no breath is left."""
    import numpy as np
    hop = RATE // 50
    n = len(samples) // hop
    power = np.zeros(n)
    for a in range(0, n, 50000):                                # a film at once would need gigabytes
        b = min(n, a + 50000)
        power[a:b] = (samples[a * hop:b * hop].astype(np.float32).reshape(-1, hop) ** 2).mean(1)
    total = len(samples) / RATE

    def quiet(lo, hi, near):
        a, b = int(math.ceil(lo * 50)), min(n, int(hi * 50))
        if b - a < 1:
            return min(max(near, lo), hi)
        part = 10 * np.log10(power[a:b] + 1.0)
        away = np.abs((np.arange(a, b) + 0.5) / 50 - near)
        return (a + int(np.argmin(part + 10 * away)) + 0.5) / 50
    starts, ends = [s[0] for s in lines], [s[1] for s in lines]
    for i, line in enumerate(lines):
        before = ends[i - 1] if i else 0.0
        after = starts[i + 1] if i + 1 < len(lines) else total
        s, e = starts[i], ends[i]
        lo = max(s - 0.2, min(s, (before + s) / 2))
        hi = min(e + 0.25, max(e, (e + after) / 2), total)
        line[0] = round(quiet(lo, min(s + 0.03, e), s), 3)
        line[1] = round(max(quiet(max(e - 0.03, s), hi, e + 0.05), line[0] + 0.05), 3)
    return lines


def _write(path, samples, rate=RATE, channels=1):
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())


def voices(lines, prints):
    """The voice of each of *lines*, 1 for the one with the most, 0 for unknown.  *prints*: one for each line, or None."""
    who = [0] * len(lines)
    known_ = [i for i, p in enumerate(prints) if p is not None and lines[i][1] - lines[i][0] >= VOICE_LONG]
    for v, members in enumerate(voice_groups.group([prints[i] for i in known_], VOICE_CUT, VOICE_JOIN), 1):
        for m in members:
            who[known_[m]] = v
    long = [i for i in range(len(lines)) if lines[i][1] - lines[i][0] >= VOICE_LONG]
    out = list(who)
    for i, line in enumerate(lines):
        if out[i] or line[1] - line[0] >= VOICE_LONG:
            continue
        a, b = max((j for j in long if j < i), default=None), min((j for j in long if j > i), default=None)
        if a is not None and b is not None and who[a] == who[b] and line[0] - lines[a][1] <= NEAR \
                and lines[b][0] - line[1] <= NEAR:
            out[i] = who[a]
    return out


def _prints(lines, samples, cancelled, progress, tell):
    """A print of each line long enough for one, or None for all when the voices cannot be told here."""
    if voice_groups.why_not():
        return None
    if voice_groups.missing():
        voice_groups.fetch(lambda a, b, *_: tell("Downloading the voices model: %d of %d MB" % (a // 1000000, b // 1000000)),
                           cancelled, None)
    out, ear = [None] * len(lines), voice_groups.Listener()
    todo = [i for i, s in enumerate(lines) if s[1] - s[0] >= VOICE_LONG]
    folder = pad_temp.mkdtemp(prefix="pad-lines-")
    try:
        done = 0
        for a in range(0, len(todo), 512):                      # so many are on the disk at a time
            if cancelled():
                raise Cancelled()
            some, paths = todo[a:a + 512], []
            for i in some:
                paths.append(os.path.join(folder, "%d.wav" % i))
                _write(paths[-1], samples[int(lines[i][0] * RATE):int(lines[i][1] * RATE)])
            with contextlib.closing(ear.each(paths)) as heard:
                for at, p in heard:
                    out[some[at]] = p
                    done += 1
                    if done % 24 == 0 or done == len(todo):
                        progress(done / len(todo))
                    if cancelled():
                        raise Cancelled()
            for p in paths:
                os.remove(p)
    finally:
        ear.close()
        shutil.rmtree(folder, ignore_errors=True)
    return out


def _heard_file(path):
    return os.path.join(cache_dir("lines"), _name("lines", FORMAT, MODEL, _stamp(path)) + ".json")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            out = json.load(f)
    except (OSError, ValueError):
        return None
    _touch(path)
    return out


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def hear(path, seconds, ears, cancelled=lambda: False, progress=lambda done, text: None, log=lambda *a: None):
    """What is said in the film *path*, *seconds* long: ``{"lines": [[start, end, words, voice], ...], "track",
    "read": seconds of sound there were, "seconds"}``."""
    kept = _load(_heard_file(path))
    kept = kept if isinstance(kept, dict) and kept.get("lines") else None
    if kept and kept.get("told", True):
        return kept
    said = "Listening to the movie…"
    progress(0.0, said)
    track = kept["track"] if kept else track_of(path)
    x = sound(path, track, cancelled, lambda v: progress(0.12 * v, said), seconds)
    words, total = [], len(x)
    for a, b in pieces(x) if not kept else ():                  # kept without its voices: only they are still to do
        words += [(s + a / RATE, e + a / RATE, w, p) for s, e, w, p in ears.words(
            x[a:b], lambda v, a=a, b=b: progress(0.12 + 0.76 * (a + v * (b - a)) / total, said))]
    lines = [s[:3] for s in kept["lines"]] if kept else snap(to_lines(words), x)
    if not lines:
        raise DraftError("PAD heard nobody speak English in this movie, so it has no lines for the callouts.")
    who, told = [0] * len(lines), False
    try:
        prints = _prints(lines, x, cancelled, lambda v: progress(0.88 + 0.12 * v, "Telling the voices apart…"),
                         lambda text: progress(0.88, text))
        if prints is not None:
            who, told = voices(lines, prints), True
    except Cancelled:
        raise
    except Exception as e:                                      # noqa: BLE001 - the lines are good without
        if cancelled():
            raise Cancelled() from e
        log("The voices of the movie could not be told apart: %s" % e, "warning")
    out = {"lines": [s + [v] for s, v in zip(lines, who)], "track": track, "read": round(total / RATE, 1),
           "seconds": round(float(seconds or 0), 1), "told": told}      # not told: the next draft tries the voices again
    _save(_heard_file(path), out)
    return out


def warning(heard):
    """What the user should know about how the film was heard, or ""."""
    lang = heard["track"]["lang"]
    if heard["seconds"] and heard["read"] < 0.95 * heard["seconds"] - 5:
        return "The movie's sound stops after %s of %s, so the lines come from that part. The file may be damaged." % (
            _clock(heard["read"]), _clock(heard["seconds"]))
    if lang and lang not in ("eng", "en", "und"):
        return "This movie has no English sound track. PAD understands English only, so the words may be wrong."
    return ""


def _clock(t):
    t = int(t)
    return "%d:%02d:%02d" % (t // 3600, t // 60 % 60, t % 60) if t >= 3600 else "%d:%02d" % (t // 60, t % 60)


def callout_words(paths, ears, cancelled=lambda: False, progress=lambda done: None):
    """``[(words, "" where none are heard; how sure, 0 to 1)]`` of the callouts *paths*.  They are heard one after the other as one sound,
    as the model takes half a minute at a time however little is in it.  What was heard is kept."""
    import numpy as np
    store = os.path.join(cache_dir("lines"), "callouts.json")
    known_ = _load(store)
    known_ = known_ if isinstance(known_, dict) and known_.get("format") == HEARD else {"format": HEARD, "words": {}}
    keys = [_name("callout", MODEL, _stamp(p)) for p in paths]
    todo = [i for i, k in enumerate(keys) if k not in known_["words"]]

    def one(i):
        out = []
        if cancelled():
            return None
        _read(["-t", "%.1f" % CALLOUT_LONGEST, "-i", os.path.abspath(paths[i]), "-map", "0:a:0", "-vn", "-ac", "1",
               "-ar", str(RATE), "-f", "s16le", "-"], cancelled, out.append)
        data = b"".join(out)
        return np.frombuffer(data[:len(data) // 2 * 2], "<i2")
    quiet, done = np.zeros(RATE, "<i2"), 0
    while done < len(todo):
        some, parts, spans, at = [], [], [], 0
        while done + len(some) < len(todo) and at < PIECE * RATE:
            batch = todo[done + len(some):done + len(some) + 32]
            with ThreadPoolExecutor(8) as pool:
                got = list(pool.map(one, batch))
            for i, x in zip(batch, got):
                if x is None:
                    raise Cancelled()
                spans.append((at / RATE, (at + len(x)) / RATE))
                parts += [x, quiet]
                at += len(x) + RATE
            some += batch
        found = [[] for _ in some]
        words = ears.words(np.concatenate(parts), lambda v: progress((done + v * len(some)) / len(todo)), spans)
        k = 0
        for s, e, w, p in words:
            mid = (s + e) / 2
            while k + 1 < len(spans) and mid >= spans[k][1] + 0.15:
                k += 1
            if p >= 0.2:
                found[k].append((w, p))
        for i, said in zip(some, found):
            text = " ".join("".join(w for w, _p in said).split())
            known_["words"][keys[i]] = [text, round(sum(p for _w, p in said) / len(said), 2)] if re.search(r"\w", text) else ["", 0]
        done += len(some)
        _save(store, known_)
    return [tuple(known_["words"][k]) for k in keys]


# ------------------------------------------------------------ matching
def tokens(text):
    return re.findall(r"\w+", re.sub(r"[’'`]", "", text.lower()))


class Callout:
    """A callout to find a line for: its slot, how long it is and what it says."""

    def __init__(self, rel, seconds, words):
        self.rel, self.seconds, self.words = rel, float(seconds), words


def joined(lines, i, j):
    return " ".join(s[2] for s in lines[i:j + 1])


def voice_of(lines, i, j):
    return next((s[3] for s in lines[i:j + 1] if s[3]), 0)


def runs(lines, longest):
    """``[(i, j)]``: every line, and lines in a row by one speaker, at most *longest* seconds together."""
    out = []
    for i, a in enumerate(lines):
        out.append((i, i))
        voice = a[3]
        for j in range(i + 1, len(lines)):
            b, gap = lines[j], lines[j][0] - lines[j - 1][1]
            if b[1] - a[0] > longest or gap > RUN_GAP or (b[3] != voice or not voice) and gap > GAP:
                break
            if voice and b[3] and b[3] != voice:
                break
            voice = voice or b[3]
            out.append((i, j))
    return out


def sure(like, seconds, slot):
    """How well a proposal fits: its words are *like* the callout's (0 to 1), and it is *seconds* long for *slot*."""
    fits = 0.7 * slot <= seconds <= OVER * slot + 0.05
    return GOOD if fits and like >= 0.45 else FAIR if fits or like >= 0.8 and seconds < slot else WEAK


def propose(callouts, lines, cancelled=lambda: False, progress=lambda done: None):
    """``{rel: {"i", "j", "like", "others": [[i, j, like], ...]}}``: for each of *callouts* the lines i to j of
    *lines*, and more of them for "Another"."""
    import numpy as np
    if not callouts or not lines:
        return {}
    every = runs(lines, min(LONGEST_RUN, max(c.seconds for c in callouts) * OVER + 0.05))
    first, last_ = np.array([i for i, _j in every]), np.array([j for _i, j in every])
    long = np.array([lines[j][1] - lines[i][0] for i, j in every])
    said = [tokens(joined(lines, i, j)) for i, j in every]
    mine = [tokens(c.words) for c in callouts]
    number, count = {}, {}
    for one in [tokens(s[2]) for s in lines] + mine:
        for t in set(one):
            number.setdefault(t, len(number))
            count[t] = count.get(t, 0) + 1
    total = len(lines) + len(mine)
    idf = np.zeros(max(1, len(number)), np.float32)
    for t, k in number.items():
        idf[k] = math.log(1 + total / count[t]) ** 2            # "you" and "the" say nothing about a line
    table = np.zeros((len(every), len(idf)), np.float32)
    for r, one in enumerate(said):
        for t in one:
            table[r, number[t]] = idf[number[t]]
    table /= np.maximum(np.linalg.norm(table, axis=1, keepdims=True), 1e-6)
    last = [lines[j][2].rstrip("\"' ")[-1:] for _i, j in every]
    asks, cries = np.array([c == "?" for c in last]), np.array([c == "!" for c in last])
    whole = [s[2].rstrip("\"' ")[-1:] in tuple(".?!") for s in lines]
    torn = np.array([W_TORN * (not whole[j]) + W_TORN * (i > 0 and not whole[i - 1] and lines[i][0] - lines[i - 1][1] < 2 * RUN_GAP)
                     for i, j in every])
    base, likes = [], []
    for c, one in zip(callouts, mine):
        if cancelled():
            raise Cancelled()
        want = np.zeros(len(idf), np.float32)
        for t in one:
            want[number[t]] = idf[number[t]]
        like = table @ (want / max(float(np.linalg.norm(want)), 1e-6))
        part = long / max(c.seconds, 0.05)
        cost = torn + np.abs(np.log(part)) + np.where(part > 1, 1.0, 0.0) * (part - 1)
        cost = cost + np.where(long > OVER * c.seconds + 0.05, 100.0 + part, 0.0)     # it would be cut off
        cost = cost - W_WORDS * like - W_ASK * (asks == c.words.rstrip().endswith("?"))
        cost = cost - W_CRY * (cries == c.words.rstrip().endswith("!"))
        base.append(cost)
        likes.append(like)
    used, out = np.zeros(len(lines) + 1), {}
    for n, k in enumerate(sorted(range(len(callouts)), key=lambda k: float(base[k].min()))):
        if cancelled():
            raise Cancelled()
        sums = np.concatenate([[0.0], np.cumsum(np.minimum(used[:-1], 4))])
        worn = (sums[last_ + 1] - sums[first]) / (last_ + 1 - first)
        took = []
        for r in np.argsort(base[k] + W_USED * worn):
            i, j = every[r]
            if all(j < a or i > b for a, b, _l in took):
                took.append([i, j, round(float(likes[k][r]), 3)])
                if len(took) > OTHERS:
                    break
        i, j, like = took[0]
        used[i:j + 1] += 1
        out[callouts[k].rel] = {"i": i, "j": j, "like": like, "others": took[1:]}
        if n % 20 == 0:
            progress((n + 1) / len(callouts))
    return out


def find(lines, text, voice=0):
    """The numbers of the *lines* that have the words *text*: those that say it word for word first, then those with
    all the words, then those with it inside a word.  *voice*: of that speaker only.  No text: all of the speaker's."""
    want = tokens(text)
    if not want and not voice:
        return []
    ranked, inside = [], " ".join(want)
    for i, line in enumerate(lines):
        if voice and line[3] != voice:
            continue
        have = tokens(line[2])
        said = " ".join(have)
        if " %s " % inside in " %s " % said or not want:
            ranked.append((0, i))
        elif all(t in have for t in want):
            ranked.append((1, i))
        elif inside in said:
            ranked.append((2, i))
    return [i for _r, i in sorted(ranked)]


# ------------------------------------------------------------ cutting
def _part(film, track, start, end, rate, dest, cancelled):
    """*start* to *end* of the film's talk as a stereo WAV in *dest*; False when *cancelled*."""
    from . import clip_cut
    start = max(0.0, start)
    try:
        got = clip_cut._run(["-ss", "%.3f" % start, "-t", "%.3f" % (end - start), "-i", os.path.abspath(film), "-map",
                             "0:a:%d" % track["n"], "-vn", "-sn", "-af", _mix(track) + "aresample=async=1:first_pts=0",
                             "-ac", "2", "-ar", str(rate), "-c:a", "pcm_s16le", "-f", "wav", dest], cancelled)
    except clip_cut.CutError as e:
        raise DraftError(str(e)) from e
    if got is None:
        return False
    if not got[0]:
        raise DraftError("The movie's sound could not be read.")
    return True


def preview(film, track, start, end, cancelled=lambda: False):
    """The part of the film as it sounds there, as a small WAV to play: its path, or None when *cancelled*."""
    name = _name("line", FORMAT, _stamp(film), track["n"], track["centre"], "%.3f" % start, "%.3f" % end)
    path = os.path.join(cache_dir("clips"), name[:2], name + ".wav")
    if os.path.isfile(path):
        _touch(path)
        return path
    if cancelled():
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path[:-4] + ".%d-%d.tmp.wav" % (os.getpid(), threading.get_ident())
    try:
        if not _part(film, track, start, end, 32000, part, cancelled):
            return None
        os.replace(part, path)
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return path


def _samples(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())


def _claim(project, film, words):
    """A new, empty file for a line: named after the film and what is said."""
    folder = os.path.join(project, FILM_LINES_DIR)
    os.makedirs(folder, exist_ok=True)
    said = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", words).split())[:60].strip(" .") or "line"
    base = "%s - %s" % (re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.splitext(os.path.basename(film))[0])[:60].strip(" ."),
                        said)
    n = 1
    while True:
        path = os.path.join(folder, "%s%s.wav" % (base, "" if n == 1 else " %d" % n))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def _power(x):
    import numpy as np
    return 10 * math.log10(float((x.astype(np.float32) ** 2).mean()) + 1e-3) if len(x) else -30.0


def _gain(stock, line):
    """dB that bring the *line* to where its callout *stock* is (both files), as far as its peak has room."""
    a, b = audio_balance.measure(stock), audio_balance.measure(line)
    if not a or not b or a.get("peak") is None or b.get("peak") is None:
        return 0.0
    gain = audio_balance.level_to(a, b)[0]
    if gain is None:                                            # too short to have a loudness
        gain = a["peak"] - b["peak"]
    return min(gain, PEAK - b["peak"])


def make(film, track, rows, project, cancelled=lambda: False, progress=lambda done, text: None, log=lambda *a: None):
    """Cut the kept *rows* (``{key: {"start", "end", "seconds", "stock", "film_words"}}``) into *project*, each without
    the film's music and as loud as its callout: ``({key: new file}, how many still have what is under them)``, or None
    when *cancelled*, with what was made removed again."""
    import numpy as np
    parts, made, lock, raw = {}, {}, threading.Lock(), set()
    for key, r in rows.items():
        parts.setdefault((r["start"], r["end"]), []).append(key)
    spans = list(parts)
    folder = pad_temp.mkdtemp(prefix="pad-lines-")
    cutting, taking, saving = "Cutting the lines…", "Taking the movie's music out…", "Fitting the lines to their callouts…"
    try:
        def cut(n):
            if cancelled():
                raise Cancelled()
            dest = os.path.join(folder, "%d.wav" % n)
            if not _part(film, track, spans[n][0] - PAD, spans[n][1] + PAD, CUT_RATE, dest, cancelled):
                raise Cancelled()
            return dest
        got = []
        with ThreadPoolExecutor(CUTTERS) as pool:
            for dest in pool.map(cut, range(len(spans))):
                got.append(dest)
                progress(0.15 * len(got) / len(spans), cutting)
        joined_, at, where = os.path.join(folder, "lines.wav"), 0, []
        with wave.open(joined_, "wb") as w:                      # one sound, with a pause after each
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(CUT_RATE)
            for (start, end), dest in zip(spans, got):
                x = _samples(dest)
                lead = min(PAD, max(0.0, start))
                where.append((at + int(lead * CUT_RATE), at + min(len(x), int((lead + end - start) * CUT_RATE))))
                w.writeframes(x.tobytes())
                w.writeframes(b"\0" * (4 * (CUT_RATE // 2)))
                at += len(x) + CUT_RATE // 2
                os.remove(dest)
        clean = _without_music(joined_, folder, cancelled, lambda v, t="": progress(0.15 + 0.65 * v, t or taking), log)
        progress(0.8, saving)
        with wave.open(joined_, "rb") as w, (wave.open(clean, "rb") if clean else wave.open(joined_, "rb")) as v:
            shift = v.getnframes() - w.getnframes()
            if clean and abs(shift) > CUT_RATE // 10 or v.getframerate() != CUT_RATE:
                raise DraftError("The movie's music could not be taken out from under the lines.")
            channels, sounds = v.getnchannels(), []
            for n, (a, b) in enumerate(where):
                w.setpos(a)
                own = np.frombuffer(w.readframes(b - a), "<i2").reshape(-1, 2)
                x = own
                if clean:
                    v.setpos(min(a, v.getnframes()))
                    x = np.frombuffer(v.readframes(b - a), "<i2").reshape(-1, channels)
                if not clean or _power(x) < _power(own) - LOST:
                    x = own
                    raw.add(n)
                sounds.append(os.path.join(folder, "s%d.wav" % n))
                _write(sounds[-1], _faded(x), CUT_RATE, x.shape[1])

        def save(item):
            n, key = item
            if cancelled():
                raise Cancelled()
            r = rows[key]
            long, faster = r["end"] - r["start"], 1.0
            if r["seconds"] < long <= OVER * r["seconds"] + 0.05:
                faster = long / r["seconds"]
            dest = _claim(project, film, r["film_words"])
            with lock:
                made[key] = dest
            _finish(sounds[n], dest, _gain(r["stock"], sounds[n]), faster, cancelled)
            with lock:
                done[0] += 1
                progress(0.8 + 0.2 * done[0] / len(rows), saving)
        done = [0]
        with ThreadPoolExecutor(CUTTERS) as pool:
            list(pool.map(save, [(n, key) for n, span in enumerate(spans) for key in parts[span]]))
        if cancelled():
            raise Cancelled()
        return made, sum(len(parts[spans[n]]) for n in raw)
    except BaseException as e:
        for path in made.values():
            for p in (path, path + ".part.wav"):
                try:
                    os.remove(p)
                except OSError:
                    pass
        if isinstance(e, Cancelled):
            return None
        raise
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _faded(x):
    """*x* with 4 ms of fade at each end, so that it does not click."""
    import numpy as np
    n = min(int(0.004 * CUT_RATE), len(x) // 2)
    out = x.astype(np.float32)
    if n:
        ramp = (np.arange(n, dtype=np.float32) / n)[:, None]
        out[:n] *= ramp
        out[-n:] *= ramp[::-1]
    return np.round(out).astype("<i2")


def _finish(src, dest, gain, faster, cancelled, more=""):
    """*src* as the new file *dest*, *gain* dB louder and said *faster* (1 is as it was).  *more*: filters after that."""
    from . import clip_cut
    chain = ("atempo=%.5f," % faster if faster > 1.0005 else "") + "volume=%.2fdB" % gain + more
    part = dest + ".part.wav"
    try:
        got = clip_cut._run(["-i", src, "-af", chain, "-c:a", "pcm_s16le", part], cancelled)
        if got is None:
            raise Cancelled()
        if not got[0]:
            raise DraftError("A line could not be saved. " + got[1])
        os.replace(part, dest)
    finally:
        try:
            os.remove(part)
        except OSError:
            pass


def _without_music(path, folder, cancelled, progress, log):
    """The voices alone in *path*: a WAV of the same length, or None when this computer cannot tell them apart."""
    why = stem_split.problem()
    if why:
        log("The movie's music stays under the lines. " + why, "warning")
        return None
    return _split(path, folder, cancelled, progress, log)["vocals"]


def _split(path, folder, cancelled, progress, log):
    """``{"vocals", "instrumental"}``: the two parts of the sound *path*, files in *folder*."""
    try:
        library, model = stem_split.ensure(
            lambda a, b: progress(0.0, "Downloading the song splitter: %d of %d MB" % (a // 1000000, b // 1000000))
            if b > 1 else None, cancelled, log)
        return stem_split.split(path, folder, library, model, lambda v: progress(v), cancelled, log)
    except stem_split.Cancelled as e:
        raise Cancelled() from e
    except stem_split.SplitError as e:
        raise DraftError(str(e)) from e
