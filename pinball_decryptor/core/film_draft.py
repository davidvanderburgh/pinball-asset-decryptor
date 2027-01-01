"""PAD-2468 Draft from a movie: a stretch of one film proposed for every clip slot of a project.

The film is not watched from end to end.  Its key frames (one every two seconds or so, and one at most cuts) are read as
small pictures, and the picture model "Search by content" uses turns each into numbers, on the processor.  A clip's own
frames are turned into numbers the same way.  A slot is then proposed the stretch, exactly as long as its clip, whose
pictures are the most like the clip's at the same places in it, with the film spread over the slots.

A film with too few key frames is played whole, and the graphics card does that where it can (``core.film_card``).

Nothing here is written into the project: a proposal is a start, an end and a box, and ``core.clip_cut`` makes the clip
when the user keeps it.
"""

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time

from . import clip_cut, film_card, film_keys, film_picture, payloads, picture_search, thumb_cache, video
from .audio_slots import replace_with_retry

FORMAT = 4                      # of the kept film numbers: a change of what is read or kept makes them again
READERS = 4                     # the film is read in this many places at once
DENSE = 0.9                     # seconds: pictures nearer than this to the one before are passed over
SPARSE = 6.0                    # seconds: key frames farther apart than this say too little
STEP = 2.0                      # seconds between pictures of a film whose key frames are too far apart
SHORTEST_FILM = 5.0             # seconds
USED = 0.25                     # seconds: how finely the film already given away is noted
OTHERS = 6                      # more stretches kept for "Another"
CREDITS = 20.0                  # seconds: a dark run at an end of the film this long is its credits
CACHE_BYTES = 1500 << 20        # previews and films' numbers kept on this PC
CACHE_AGE = 30 * 86400
PREVIEW = (480, 270)            # pixels a small clip fits in
SCENE = (640, 360)              # and one the user cuts from
STILL = (240, 180)              # and one frame of the film, for its strip
TILES = 14                      # frames in the strip
DRAFT_FILE = ".film_draft.json"  # the draft of a project, in its folder
WHOLE = "whole"                 # a box: the whole picture, bars and all
FILETYPES = (("Movies", "*.mkv *.mp4 *.m4v *.mov *.avi *.webm *.ts *.m2ts *.wmv *.mpg *.mpeg"), ("All files", "*.*"))
GOOD, FAIR = "good", "fair"
WEAK = "weak"


class DraftError(Exception):
    """Why there is no draft, in a sentence for the window."""


class Cancelled(Exception):
    pass


def offered(mfr):
    """Whether *mfr* has the Video tab's "Draft from a movie"."""
    return mfr is not None and bool(mfr.capabilities.replace_video)


def cache_dir(*more):
    base = os.environ.get("PAD_DRAFT_CACHE") or os.path.join(os.path.dirname(payloads.cache_root()), "drafts")
    return os.path.join(base, *more)


def trim_cache():
    """Drop the kept previews and film numbers that were not used for a month, then the longest unused beyond the
    limit."""
    for ext in (".mp4", ".webm", ".npz", ".wav", ".jpg", ".json"):
        thumb_cache.trim(CACHE_BYTES, CACHE_AGE, cache_dir(), ext)


def _model():
    return payloads.HOST_PAYLOADS[picture_search.MODELS[0]].sha256[:12]


def _stamp(path):
    st = os.stat(path)
    return "%s|%d|%d" % (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)


def _name(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8", "surrogatepass")).hexdigest()


def _touch(path):
    try:
        os.utime(path)
    except OSError:
        pass


# ------------------------------------------------------------------ the film
class Film:
    """What was read of a film.  ``times`` (seconds), ``vecs`` (one row of numbers per picture) and ``good`` (it shows
    something); ``size`` as it is shown; ``box`` the picture inside its bars, as fractions; ``first`` to ``last`` the
    part between its credits; ``hdr`` as :func:`film_picture.hdr_kind`."""

    def __init__(self, path, seconds, size, box, hdr, times, vecs, good, first, last):
        self.path, self.seconds, self.size, self.box, self.hdr = path, float(seconds), tuple(size), tuple(box), hdr
        self.times, self.vecs, self.good = times, vecs, good
        self.first, self.last = float(first), float(last)

    HEAD = ("seconds", "size", "box", "hdr", "first", "last")

    def head(self):
        """All but the pictures: enough to cut from the film, see :meth:`from_head`."""
        return {k: getattr(self, k) for k in self.HEAD}

    @classmethod
    def from_head(cls, path, head, times=None, vecs=None, good=None):
        return cls(path, head["seconds"], head["size"], head["box"], head["hdr"], times, vecs, good, head["first"],
                   head["last"])

    def box_for(self, slot):
        """The largest piece of the film's picture with the shape of *slot*, as fractions of the whole frame."""
        x, y, w, h = self.box
        bx, by, bw, bh = clip_cut.largest_box((self.size[0] * w, self.size[1] * h), slot)
        return (x + bx * w, y + by * h, bw * w, bh * h)


def _film_file(path):
    return os.path.join(cache_dir("films"), _name(FORMAT, _model(), _stamp(path)) + ".npz")


def known(path):
    """The :class:`Film` read earlier, or None."""
    import numpy as np
    try:
        kept = _film_file(path)
        with np.load(kept, allow_pickle=False) as z:
            head = json.loads(z["head"].tobytes().decode("utf-8"))
            film = Film.from_head(path, head, z["times"], z["vecs"].astype(np.float32), z["good"])
    except Exception:                                           # noqa: BLE001 - missing or damaged: read it again
        return None
    _touch(kept)
    return film


def _keep(film):
    import numpy as np
    kept = _film_file(film.path)
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    tmp = kept + ".%d.tmp" % os.getpid()
    with open(tmp, "wb") as f:
        np.savez(f, head=np.frombuffer(json.dumps(film.head()).encode("utf-8"), np.uint8), times=film.times,
                 vecs=film.vecs.astype(np.float16), good=film.good)
    os.replace(tmp, kept)


def _ffmpeg():
    found = video.find_ffmpeg()
    if not found:
        raise DraftError("Reading a movie needs ffmpeg, and PAD cannot find it.")
    return found


def open_film(path):
    """``(seconds, shown size, picture box, hdr kind)`` of the film *path*; raises :class:`DraftError`."""
    ffmpeg = _ffmpeg()
    if video.backend_for(path) is not None:
        raise DraftError("Pick a video file, such as an MP4 or an MKV.")
    info = video.detect_video_info(path)
    if info is None or not info.width:
        raise DraftError("This file has no picture PAD can read.")
    seconds = info.duration or video.probe_video_duration(path) or 0.0
    if seconds < SHORTEST_FILM:
        raise DraftError("This file is too short to draft from. Pick a movie, or a longer clip.")
    try:
        size = clip_cut.picture(path)
    except (clip_cut.CutError, subprocess.TimeoutExpired) as e:
        raise DraftError(str(e) if isinstance(e, clip_cut.CutError) else "This file could not be read.") from None
    # the bars are looked for in the frame as it is stored; a fraction of it is the same piece of it as it is shown
    fw, fh = info.width, info.height
    bars = film_picture.inside_bars(ffmpeg, path, (fw, fh), seconds)
    box = (0.0, 0.0, 1.0, 1.0) if bars is None else (bars[2] / fw, bars[3] / fh, bars[0] / fw, bars[1] / fh)
    hdr = film_picture.hdr_kind(path, ffmpeg)
    if hdr and not film_picture.can_convert(ffmpeg):
        hdr = ""
    return seconds, size, box, hdr


def _look_chain(size, box, hdr, thin, card=None):
    """The filters from the film's frame to the picture the model reads: whole, on a grey square.  Of a film played by
    the *card* only the frames looked at leave it."""
    side = picture_search.SIZE
    x, y, w, h = box
    pw, ph = size[0] * w, size[1] * h
    k = side / max(pw, ph)
    chain = ["select='isnan(prev_selected_t)+gte(t-prev_selected_t,%s)'" % thin] + ([card.down] if card else [])
    if tuple(box) != (0.0, 0.0, 1.0, 1.0):
        chain.append("crop=iw*%.6f:ih*%.6f:iw*%.6f:ih*%.6f" % (w, h, x, y))
    chain.append("scale=%d:%d:flags=fast_bilinear" % (max(2, round(pw * k / 2) * 2), max(2, round(ph * k / 2) * 2)))
    if hdr:
        chain += ["format=yuv420p10le"] + film_picture.to_sdr(hdr)
    grey = "0x%02x%02x%02x" % ((picture_search.GREY,) * 3)
    return ",".join(chain + ["pad=%d:%d:-1:-1:%s" % (side, side, grey), "showinfo=checksum=0"])


_PTS = re.compile(rb"pts_time:\s*(-?[\d.]+)")


def _origin(ffmpeg, path):
    """The time the file gives its first moment: ffmpeg counts from there, the film's index does not."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", path], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=video._CREATE_FLAGS)
    got = re.search(rb"Duration:[^\n]*?start:\s*(-?[\d.]+)", r.stderr)
    return float(got.group(1)) if got else 0.0


def _read_part(ffmpeg, path, start, seconds, chain, keys, put, stop, index=None, origin=0.0, card=None):
    """Read the pictures of one part of the film and hand each to *put(time, picture)*.  With *index* (the film's
    :class:`film_keys.Keys`) only its key frames come off the disk, or without *keys* all of it in large pieces; raises
    :class:`film_keys.BadIndex` when that did not go through.  A *card* (:class:`film_card.Card`) plays it, and what it
    does not play to the end raises :class:`film_card.Failed`."""
    import numpy as np
    side = picture_search.SIZE
    size = side * side * 3
    args = [ffmpeg, "-hide_banner", "-nostats", "-v", "info", "-nostdin", "-threads", "1" if card else "0"]
    # the loop filter only smooths what is about to be made many times smaller
    args += ["-skip_loop_filter", "all", "-skip_frame", "nokey" if keys else "noref"]
    args += card.args if card else []
    if index is None:
        args += ["-ss", "%.3f" % start, "-t", "%.3f" % seconds, "-i", path]
    else:
        args += ["-copyts", "-f", "matroska", "-i", "-"]
        chain = "select='gte(t,%.3f)*lt(t,%.3f)'," % (start + origin, start + seconds + origin) + chain
    args += ["-map", "0:V:0", "-an", "-sn", "-dn",
             "-vf", chain, "-vsync", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    # no more urgent than the model's helper: ahead of it, four readers leave the model waiting for the processor
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL if index is None else subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=video._CREATE_FLAGS | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    when = queue.Queue()

    def _listen():
        for line in proc.stderr:
            if b"showinfo" in line:
                got = _PTS.search(line)
                if got:
                    when.put(float(got.group(1)))
        when.put(None)
    ear = threading.Thread(target=_listen, daemon=True, name="pad-film-times")
    ear.start()
    fed = []                                                    # what became of the feeding: True, or why it failed

    def _feed():
        try:
            try:
                (index.feed if keys else index.stretch)(proc.stdin, start + origin, start + seconds + origin,
                                                        lambda: stop() or proc.poll() is not None)
            finally:
                proc.stdin.close()
            fed.append(True)
        except Exception as e:                                  # noqa: BLE001 - told below
            fed.append(e)
    hand = threading.Thread(target=_feed, daemon=True, name="pad-film-feed")
    if index is not None:
        hand.start()
    last, done, had = [time.monotonic()], threading.Event(), []

    def _watch():
        """A card that hangs says nothing, and a read from ffmpeg would wait for it for ever."""
        while not done.wait(0.5):
            if stop() or time.monotonic() - last[0] > film_card.STILL:
                proc.kill()
                return
    if card:
        threading.Thread(target=_watch, daemon=True, name="pad-film-watch").start()
    whole = False
    try:
        while not stop():
            data = proc.stdout.read(size)
            if len(data) < size:
                whole = True
                break
            at = when.get(timeout=60)
            if at is None:
                break
            if index is not None:
                # counted from the start ffmpeg would have been told, to the last digit: half a millisecond decides
                # between two stretches that are equally like a clip, and a film's draft is the same either way
                at = round(at - origin - round(start, 3), 6)
            had.append(max(0.0, at))
            put(start + had[-1], np.frombuffer(data, np.uint8).reshape(side, side, 3))
            last[0] = time.monotonic()                          # the model may have kept it waiting
        if card and not stop():
            _played_to_the_end(proc, had, seconds, fed if index is not None else [True], hand)
        elif index is not None and whole:
            hand.join(10)
            try:
                code = proc.wait(10)
            except subprocess.TimeoutExpired:
                code = "none"
            if fed != [True] or code != 0:
                raise film_keys.BadIndex("ffmpeg said %s, the feeding %r" % (code, fed))
    except queue.Empty:
        if card:
            raise film_card.Failed("no time for a picture") from None
        if index is not None:
            raise film_keys.BadIndex("no time for a picture") from None
    finally:
        done.set()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if index is not None:
            hand.join(10)                                       # ffmpeg is gone, so its pipe takes no more
        ear.join(5)
        proc.stdout.close()
        proc.stderr.close()


def _played_to_the_end(proc, had, seconds, fed, hand):
    """Raise unless the card gave all the pictures (*had*: their times) of a part of *seconds*.  ffmpeg may say that all
    is well after a card stopped half way, so a stretch without a picture counts too."""
    if hand.ident:
        hand.join(10)
    try:
        code = proc.wait(10)
    except subprocess.TimeoutExpired:
        code = "none"
    if fed and isinstance(fed[0], film_keys.BadIndex):
        raise fed[0]
    times = [0.0] + had + [seconds]
    gap = max(b - a for a, b in zip(times, times[1:]))
    if code != 0 or fed != [True] or gap > SPARSE:
        raise film_card.Failed("ffmpeg said %s, the feeding %r, %.1f seconds without a picture" % (code, fed, gap))


def _light(pic, size, box):
    """``(it shows something, how much of it is black)`` of one prepared film picture."""
    side = picture_search.SIZE
    pw, ph = size[0] * box[2], size[1] * box[3]
    k = side / max(pw, ph)
    w, h = max(2, int(pw * k)), max(2, int(ph * k))
    x, y = (side - w) // 2, (side - h) // 2
    grey = pic[y + 1:y + h - 1, x + 1:x + w - 1].mean(2)
    if not grey.size:
        return False, 1.0
    return bool(grey.mean() > 14 and grey.std() > 10), float((grey < 24).mean())


def credits_at(times, dark, seconds):
    """``(first, last)``: where the film starts and ends without its opening and closing credits, which are a long run
    of pictures that are mostly black.  Only looked for in the first and last seventh of it."""
    import numpy as np
    black = np.asarray(dark) > 0.75

    def run(ts, bs, limit):
        """How far from the end at 0 the run goes."""
        far = 0.0
        some = 0
        for n, (t, b) in enumerate(zip(ts, bs), 1):
            if t > limit:
                break
            some += bool(b)
            if b and some >= 0.7 * n:
                far = t
        return far if far >= CREDITS else 0.0
    times = np.asarray(times)
    limit = seconds / 7.0
    return run(times, black, limit), seconds - run(seconds - times[::-1], black[::-1], limit)


def logos_end(times, good, seconds):
    """Where the studio logos before a film end: at its last black moment in the first two and a half minutes.  A short
    film gets less of a look, so a trailer keeps its beginning."""
    limit = min(150.0, seconds / 40.0)
    return max((float(t) for t, g in zip(times, good) if t <= limit and not g), default=0.0)


class _Eyes:
    """The picture model, fed from many threads and run by one."""

    def __init__(self, files, stop):
        self.jobs = queue.Queue(maxsize=256)
        self.stop, self.files, self.error = stop, files, None
        self.thread = threading.Thread(target=self._work, daemon=True, name="pad-film-eyes")
        self.thread.start()

    def put(self, pic, done):
        while not (self.stop() or self.error):
            try:
                return self.jobs.put((pic, done), timeout=0.2)
            except queue.Full:
                continue

    def _work(self):
        import numpy as np
        helper = None
        try:
            helper = picture_search.Helper(self.files)
            last = False
            while not last and not self.stop():
                batch = []
                while len(batch) < picture_search.BATCH and not last:
                    try:
                        got = self.jobs.get(timeout=0.3)
                    except queue.Empty:
                        break
                    if got is None:
                        last = True
                    else:
                        batch.append(got)
                if batch:
                    for (_pic, done), vec in zip(batch, helper.pictures(np.stack([p for p, _d in batch]))):
                        done(vec)
        except Exception as e:                                  # noqa: BLE001 - told to whoever is waiting
            self.error = e
        finally:
            if helper is not None:
                helper.close()

    def finish(self):
        while self.thread.is_alive() and not (self.stop() or self.error):
            try:
                self.jobs.put(None, timeout=0.2)
                break
            except queue.Full:
                continue
        while self.thread.is_alive():
            self.thread.join(0.3)
        if self.error is not None:
            raise self.error


def look(path, clips, files, cancelled=lambda: False, progress=lambda film, clips: None,
         opened=lambda seconds, size, box, hdr: None, said=lambda text: None):
    """Read the film *path* and the *clips* (:class:`Clip`), side by side: the :class:`Film`; every clip gets its
    numbers, or the reason it has none.  *files*: ``picture_search.ensure()``'s.  *progress(film, clips)*: 0 to 1
    each.  *opened* gets what :func:`open_film` says, as soon as it is known.  *said* gets a sentence for the log on how
    a film that has to be played whole is."""
    failed = []

    def stop():
        return bool(cancelled() or failed)
    film = known(path)
    if film is not None:
        opened(film.seconds, film.size, film.box, film.hdr)
    todo = _recall(clips)
    if film is not None and not todo:
        progress(1.0, 1.0)
        return film
    eyes = _Eyes(files, stop)
    share = {"film": 1.0 if film is not None else 0.0, "clips": 0.0 if todo else 1.0}

    def tell(what, value):
        share[what] = max(share[what], min(1.0, value))
        progress(share["film"], share["clips"])
    out = []

    def guarded(fn, *args):
        def run():
            try:
                fn(*args)
            except Exception as e:                              # noqa: BLE001 - raised again below
                failed.append(e)
        t = threading.Thread(target=run, daemon=True, name="pad-film-read")
        t.start()
        return t
    threads = [guarded(_look_clips, todo, eyes, stop, lambda v: tell("clips", v))] if todo else []
    if film is None:
        threads.append(guarded(lambda: out.append(_sample(path, eyes, stop, lambda v: tell("film", v), opened, said))))
    for t in threads:
        t.join()
    try:
        if cancelled():
            raise Cancelled()
        if failed:
            raise failed[0]
        eyes.finish()
        if cancelled():
            raise Cancelled()
    except BaseException:
        failed.append(None)                                     # lets the model's thread go
        raise
    _note(todo)
    if film is None:
        film = out[0]()
        _keep(film)
    progress(1.0, 1.0)
    return film


def _pick_card(ffmpeg, path, seconds, size, box, hdr, stop, index, origin):
    """:func:`film_card.choose` for this film."""
    info = video.detect_video_info(path)
    held = {}

    def play(card, start, long, put):
        if index is not None and start not in held:
            held.clear()
            held[start] = film_card.Held(index, start + origin, start + long + origin, stop)
        _read_part(ffmpeg, path, start, long, _look_chain(size, box, hdr, STEP - 0.05, card), False, put, stop,
                   held.get(start), origin, card)
    return film_card.choose(info.pix_fmt if info else "", seconds, play, lambda pic: _light(pic, size, box)[0], stop)


def _sample(path, eyes, stop, progress, opened, said=lambda text: None):
    """Hand the film's pictures to *eyes*; what is returned makes the :class:`Film` once they have been looked at."""
    import numpy as np
    ffmpeg = _ffmpeg()
    seconds, size, box, hdr = open_film(path)
    opened(seconds, size, box, hdr)
    seen = []
    lock = threading.Lock()

    def read(keys, index=None, origin=0.0, card=None):
        del seen[:]
        parts = READERS if seconds > 120 else 1
        each = seconds / parts
        far = [0.0] * parts
        failed, lost = [], []

        def one(i):
            def put(at, pic):
                good, dark = _light(pic, size, box)
                row = [at, good, dark, None, i]
                with lock:
                    seen.append(row)
                eyes.put(pic, lambda vec: row.__setitem__(3, np.asarray(vec, np.float32).copy()))
                far[i] = min(1.0, (at - i * each) / each)
                progress(sum(far) / parts * 0.98)

            def part(card):
                _read_part(ffmpeg, path, i * each, each, _look_chain(size, box, hdr, DENSE if keys else STEP - 0.05, card),
                           keys, put, lambda: stop() or bool(failed), index, origin, card)
            try:
                try:
                    part(card)
                except film_card.Failed:
                    with lock:
                        seen[:] = [r for r in seen if r[4] != i]
                        lost.append(i)
                    if len(lost) == 1:
                        said("The graphics card stopped playing the movie. The processor plays that part again.")
                    part(None)
            except Exception as e:                              # noqa: BLE001
                failed.append(e)
        threads = [threading.Thread(target=one, args=(i,), daemon=True, name="pad-film-part") for i in range(parts)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if failed:
            raise failed[0]
    index = film_keys.load(path, seconds)
    origin = _origin(ffmpeg, path) if index is not None else 0.0

    def fast(keys):
        """Read by the film's index; False when that does not go through."""
        try:
            read(keys, index, origin, None if keys else by())
        except film_keys.BadIndex:
            return False
        return True

    def by():
        """What plays the film when it is played whole: a card, or None for the processor."""
        if not chosen:
            chosen.append(_pick_card(ffmpeg, path, seconds, size, box, hdr, stop, index, origin))
            card, times = chosen[0]
            if seconds >= film_card.WORTH and not stop():
                said("This movie has too few key frames, so it is played through whole. " + (
                    "The graphics card plays it, %.1f times as fast as the processor." % times if card else
                    "The processor plays it, which can take 20 minutes or more for a 4K movie."))
        return chosen[0][0]
    chosen = []

    def few():
        return not stop() and len(seen) < seconds / SPARSE
    if index is None or index.count(DENSE) >= seconds / SPARSE and not fast(True):
        read(True)
        index = None
    if few() and (index is None or not fast(False)) and not stop():
        read(False, card=by())
    if not seen and not stop():
        raise DraftError("No pictures could be read from this movie.")

    def finish():
        rows = sorted((r for r in seen if r[3] is not None), key=lambda r: r[0])
        if not rows:
            raise DraftError("No pictures could be read from this movie.")
        times = np.array([r[0] for r in rows], np.float64)
        first, last = credits_at(times, [r[2] for r in rows], seconds)
        first = max(first, logos_end(times, [r[1] for r in rows], seconds))
        return Film(path, seconds, size, box, hdr, times, np.stack([r[3] for r in rows]),
                    np.array([r[1] for r in rows], bool), first, last)
    return finish


# ----------------------------------------------------------------- the slots
class Clip:
    """A slot's own clip.  ``rel`` names the slot, ``path`` is the clip as the card has it, ``seconds`` its length,
    ``size`` its picture's.  ``why`` says why it is left out ("blank", "unreadable"), "" when it is not."""

    def __init__(self, rel, path, seconds, size):
        self.rel, self.path, self.seconds, self.size = rel, path, float(seconds or 0.0), tuple(size)
        self.vecs, self.sha, self.why = None, "", ""


def _clip_file():
    return os.path.join(cache_dir("clips"), _name(FORMAT, _model()) + ".npz")


_clips_lock = threading.Lock()


def _known_clips():
    """``{hash: numbers}`` of every clip looked at before; no numbers = it is blank."""
    import numpy as np
    try:
        with np.load(_clip_file(), allow_pickle=False) as z:
            vecs, out, at = z["vecs"], {}, 0
            for sha, n in json.loads(z["head"].tobytes().decode("utf-8")):
                out[sha] = vecs[at:at + n]
                at += n
            return out if at == len(vecs) else {}
    except Exception:                                           # noqa: BLE001 - missing or damaged: look again
        return {}


def _recall(clips):
    """Give the *clips* seen before their numbers: the ones that are left."""
    import numpy as np
    have, todo = _known_clips(), []
    for c in clips:
        try:
            c.sha = picture_search.content_hash(c.path, os.path.getsize(c.path))
        except OSError:
            c.why = "unreadable"
            continue
        if c.sha not in have:
            todo.append(c)
        elif len(have[c.sha]):
            c.vecs = have[c.sha].astype(np.float32)
        else:
            c.why = "blank"
    return todo


def _note(clips):
    import numpy as np
    new = {c.sha: c.vecs if c.vecs is not None else np.zeros((0, picture_search.DIM), np.float32)
           for c in clips if c.sha and c.why != "unreadable"}
    if not new:
        return
    with _clips_lock:
        have = _known_clips()
        have.update(new)
        path = _clip_file()
        tmp = path + ".%d.tmp" % os.getpid()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "wb") as f:
                np.savez(f, head=np.frombuffer(json.dumps([[k, len(v)] for k, v in have.items()]).encode(), np.uint8),
                         vecs=np.concatenate([v.astype(np.float16) for v in have.values()]))
            os.replace(tmp, path)
        except OSError:
            pass                                                # only a second look next time


def _shows_something(pics):
    """Whether any of a clip's prepared pictures has more than one flat color in it."""
    side = picture_search.SIZE
    third = side // 3
    return any(float(p[third:side - third].std(axis=(0, 1)).max()) > 4 for p in pics)


def _look_clips(clips, eyes, stop, progress):
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    first, same = {}, []
    for c in clips:
        if c.sha in first:
            same.append(c)
        else:
            first[c.sha] = c
    done = [0]
    lock = threading.Lock()

    def one(c):
        if stop():
            return
        pics = picture_search.look(c.path, "video")
        if not pics:
            c.why = "unreadable"
        elif not _shows_something(pics):
            c.why = "blank"
        else:
            c.vecs = np.zeros((len(pics), picture_search.DIM), np.float32)
            for i, p in enumerate(pics):
                eyes.put(p, lambda vec, i=i: c.vecs.__setitem__(i, vec))
        with lock:
            done[0] += 1
            progress(done[0] / len(first))
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, first.values()))
    for c in same:                      # the same array: it is filled as the first one's pictures are looked at
        c.vecs, c.why = first[c.sha].vecs, first[c.sha].why


# -------------------------------------------------------------- the matching
#: How a stretch is scored: the likeness of its pictures to the clip's (0 to about 0.6), less what speaks against it.
W_USED = 0.30                   # all of it was given to another slot already
W_BAD = 0.40                    # all its pictures are black or flat
W_CUT_START = 0.015             # it starts right on a cut: a bonus
W_FLASH = 0.03                  # a cut in its first or last half second: another shot flashes by
W_CUT_SHORT = 0.02              # a cut inside a stretch too short for one
SHORT = 3.0                     # seconds
SAME_SHOT = 0.80                # pictures less alike than this are two shots
SURE_GOOD, SURE_FAIR = 0.40, 0.22


def _centred(vecs, mean):
    import numpy as np
    out = vecs - mean
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-6)


def cuts(film):
    """The times (seconds) at which the film goes from one shot to another."""
    import numpy as np
    near = (film.vecs[1:] * film.vecs[:-1]).sum(1) if len(film.vecs) > 1 else np.zeros(0)
    return film.times[1:][near < SAME_SHOT]


class Matcher:
    """Finds the film's best stretch for a clip, knowing what the other slots were given."""

    def __init__(self, film, mean):
        import numpy as np
        self.film = film
        good = film.good & (film.times >= film.first) & (film.times <= film.last)
        self.bad = ~good
        self.vecs = _centred(film.vecs, film.vecs[good].mean(0) if good.any() else film.vecs.mean(0))
        self.mean = mean
        self.cuts = cuts(film)
        self.used = np.zeros(int(film.seconds / USED) + 2, np.float64)
        self.kept = {}                  # what does not change as film is given away, for each clip

    def _starts(self, long, places):
        """Every start worth trying: on each picture, and with each of the clip's own frames on each picture."""
        import numpy as np
        f = self.film
        lo, hi = f.first, max(f.first, f.last - long)
        t = f.times[~self.bad] if (~self.bad).any() else f.times
        starts = np.concatenate([t] + [t - p for p in places] + [[lo]])
        return np.unique(np.round(np.clip(starts, lo, hi), 3))

    def _nearest(self, at, lo, hi):
        """The film picture nearest to each time *at*, from inside *lo* to *hi* when there is one there."""
        import numpy as np
        t = self.film.times
        i = np.clip(np.searchsorted(t, at), 0, len(t) - 1)
        before = np.maximum(i - 1, 0)
        i = np.where(np.abs(t[before] - at) <= np.abs(t[i] - at), before, i)
        a, b = np.searchsorted(t, lo), np.searchsorted(t, hi, "right") - 1
        return np.where(b >= a, np.clip(i, a, np.maximum(a, b)), i)

    def score(self, clip):
        """``(starts, likeness, worth)``: worth is the likeness less what speaks against each start."""
        if clip.rel not in self.kept:
            self.kept[clip.rel] = self._weigh(clip)
        starts, ends, alike, worth = self.kept[clip.rel]
        return starts, alike, worth - W_USED * self._taken(starts, ends)

    def _weigh(self, clip):
        import numpy as np
        long = min(clip.seconds, self.film.last - self.film.first)
        places = np.array([p * long / clip.seconds for p in picture_search.frame_times(clip.seconds)][:len(clip.vecs)])
        starts = self._starts(long, places)
        ends = starts + long
        like = _centred(clip.vecs, self.mean) @ self.vecs.T
        rows = [self._nearest(starts + p, starts, ends) for p in places]
        alike = np.mean([like[k][r] for k, r in enumerate(rows)], axis=0)
        worth = alike - W_BAD * np.mean([self.bad[r] for r in rows], axis=0)
        c = self.cuts
        if len(c):
            first = np.searchsorted(c, starts - 0.05)
            on = (first < len(c)) & (np.abs(c[np.minimum(first, len(c) - 1)] - starts) <= 0.05)
            a, b = np.searchsorted(c, starts + 0.05, "right"), np.searchsorted(c, ends)
            head = np.searchsorted(c, np.minimum(starts + 0.5, ends)) - a
            tail = b - np.searchsorted(c, np.maximum(ends - 0.5, starts + 0.05))
            worth = worth + W_CUT_START * on - W_FLASH * ((head > 0) | (tail > 0))
            if long < SHORT:
                worth = worth - W_CUT_SHORT * (b > a)
        return starts.astype(np.float32), ends.astype(np.float32), alike.astype(np.float32), worth.astype(np.float32)

    def _taken(self, starts, ends):
        """How much of each stretch other slots have (1 = all of it once; it counts up to three times)."""
        import numpy as np
        total = np.concatenate([[0.0], np.cumsum(np.minimum(self.used, 3.0))])
        a = np.clip((starts / USED).astype(int), 0, len(self.used) - 1)
        b = np.clip(np.ceil(ends / USED).astype(int), a + 1, len(self.used))
        return (total[b] - total[a]) / (b - a)

    def give(self, start, end):
        self.used[int(start / USED):max(int(start / USED) + 1, int(-(-end // USED)))] += 1.0


def sure(alike):
    return GOOD if alike >= SURE_GOOD else FAIR if alike >= SURE_FAIR else WEAK


def propose(film, clips, cancelled=lambda: False, progress=lambda done: None):
    """``{rel: {"start", "end", "sure", "like", "others"}}`` for the *clips* that have numbers.  ``others``: more
    stretches, best first, as ``[start, likeness]``.  Slots with the very same clip get the very same stretch."""
    import numpy as np
    groups = {}
    for c in clips:
        if c.vecs is not None and len(c.vecs) and not c.why and c.seconds > 0:
            groups.setdefault((c.sha or c.rel, round(c.seconds, 3)), []).append(c)
    if not groups:
        return {}
    firsts = [g[0] for g in groups.values()]
    m = Matcher(film, np.concatenate([c.vecs for c in firsts]).mean(0))
    if len(firsts) < 8:                 # too few clips to know what they have in common
        m.mean = film.vecs.mean(0)
    clear = {}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as pool:
        for n, (c, got) in enumerate(zip(firsts, pool.map(lambda c: None if cancelled() else m.score(c), firsts))):
            if got is None:
                raise Cancelled()
            clear[c.rel] = float(got[1].max())
            progress(0.7 * (n + 1) / len(firsts))
    # a long clip fits in few places, so it chooses first; then the ones that know best what they want
    order = sorted(firsts, key=lambda c: (0, -c.seconds) if c.seconds >= 20 else (1, -clear[c.rel]))
    picks = {}
    for n, c in enumerate(order):
        if cancelled():
            raise Cancelled()
        starts, alike, worth = m.score(c)
        i = int(np.argmax(worth))
        long = min(c.seconds, film.last - film.first)
        picks[c.rel] = [float(starts[i]), float(starts[i]) + long, float(alike[i])]
        m.give(starts[i], starts[i] + long)
        progress(0.7 + 0.1 * (n + 1) / len(order))
    out = {}
    for n, group in enumerate(groups.values()):
        if cancelled():
            raise Cancelled()
        c = group[0]
        start, end, alike = picks[c.rel]
        row = {"start": round(start, 3), "end": round(end, 3), "sure": sure(alike), "like": round(alike, 4),
               "others": _others(m, c, start, end)}
        for same in group:
            out[same.rel] = dict(row)
        progress(0.8 + 0.2 * (n + 1) / len(groups))
    return out


def _others(m, clip, start, end):
    """The next best stretches for *clip*, none of them over another."""
    import numpy as np
    starts, alike, worth = m.score(clip)
    long, taken, found = end - start, [start], []
    gap = max(1.0, min(long, m.film.seconds / 40.0))
    for i in np.argsort(-worth):
        s = float(starts[i])
        if all(abs(s - t) >= gap for t in taken):
            taken.append(s)
            found.append([round(s, 3), round(float(alike[i]), 4)])
            if len(found) >= OTHERS:
                break
    return found


# ------------------------------------------------------------ the small clips
def _small(film, start, seconds, box, size, fmt, codec, cancelled):
    """The stretch of the film cut to *box* (fractions) and made *size*, without sound, in the cache: its path, or None
    when *cancelled*."""
    webm = fmt == "webm"
    name = _name(FORMAT, _stamp(film.path), "%.3f" % start, "%.3f" % seconds, ["%.5f" % v for v in box], size, webm)
    path = os.path.join(cache_dir("clips"), name[:2], name + (".webm" if webm else ".mp4"))
    if os.path.isfile(path):
        _touch(path)
        return path
    if cancelled():
        return None
    x, y, w, h = box
    chain = ["setpts=PTS-STARTPTS", "crop=iw*%.6f:ih*%.6f:iw*%.6f:ih*%.6f" % (w, h, x, y),
             "scale=%d:%d:flags=fast_bilinear" % size]
    chain += (["format=yuv420p10le"] + film_picture.to_sdr(film.hdr) if film.hdr else ["format=yuv420p"]) + ["setsar=1"]
    codec = codec + (["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "900k"] if webm
                     else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-movflags", "+faststart"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    root, ext = os.path.splitext(path)
    part = "%s.%d-%d.tmp%s" % (root, os.getpid(), threading.get_ident(), ext)
    try:
        # the loop filter only smooths what is about to be made many times smaller
        got = clip_cut._run(["-skip_loop_filter", "all", "-ss", "%.3f" % start, "-t", "%.3f" % seconds, "-i",
                             os.path.abspath(film.path), "-map", "0:V:0", "-an", "-map_metadata", "-1",
                             "-vf", ",".join(chain)] + codec + ["-pix_fmt", "yuv420p", part], cancelled)
        if got is None:
            return None
        worked, said = got
        if not worked or not os.path.getsize(part):
            raise DraftError("This part of the movie could not be read.%s" % (" " + said if said else ""))
        os.replace(part, path)
    except clip_cut.CutError as e:
        raise DraftError(str(e)) from e
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return path


def _fit(size, room):
    k = min(room[0] / size[0], room[1] / size[1])
    return tuple(max(2, round(n * k / 2) * 2) for n in size)


def preview(film, start, seconds, slot, fmt="mp4", cancelled=lambda: False, box=None):
    """A small clip of the film, as long and of the shape of the slot's, without sound: its path, or None when
    *cancelled*.  *box*: another piece of the picture than :meth:`Film.box_for`'s, or :data:`WHOLE`."""
    if box == WHOLE:
        return _small(film, start, seconds, (0.0, 0.0, 1.0, 1.0), _fit(film.size, PREVIEW), fmt, [], cancelled)
    return _small(film, start, seconds, tuple(box or film.box_for(slot)), _fit(slot, PREVIEW), fmt, [], cancelled)


def scene(film, start, seconds, fmt="mp4", cancelled=lambda: False):
    """A stretch of the film with its whole picture, to choose a part from.  It can be wound to any frame quickly."""
    return _small(film, start, seconds, (0.0, 0.0, 1.0, 1.0), _fit(film.size, SCENE), fmt, ["-g", "12"], cancelled)


# ---------------------------------------------------- the film as a strip of scenes (PAD-2562)
def scenes(film, picks):
    """The whole film as one piece for each of *picks* (``(key, start)``), in the order they come in it:
    ``[{"key", "at", "from", "to"}]``.  Two pieces meet at the last cut before the later one starts, or half way when
    there is no cut between them.  Picks with the same start share their piece evenly."""
    groups = {}
    for key, at in picks:
        groups.setdefault(float(at), []).append(key)
    starts, times = sorted(groups), [float(t) for t in cuts(film)]
    edges = [0.0]
    for a, b in zip(starts, starts[1:]):
        between = [t for t in times if a < t <= b + 0.05]
        edges.append(min(between[-1], b) if between else (a + b) / 2)
    edges.append(float(film.seconds))
    out = []
    for at, lo, hi in zip(starts, edges, edges[1:]):
        keys = groups[at]
        each = (hi - lo) / len(keys)
        out += [{"key": k, "at": at, "from": round(lo + i * each, 3), "to": round(lo + (i + 1) * each, 3)}
                for i, k in enumerate(keys)]
    return out


def tile_times(seconds):
    """The times of the frames shown along the strip."""
    return [seconds * (i + 0.5) / TILES for i in range(TILES)]


def frames(path, wanted, size, hdr, cancelled=lambda: False, made=lambda i, path: None, exact=True):
    """One small picture of the film *path* for each of *wanted* (``(time, box)``): their paths, "" for one that could
    not be made or was not there yet when *cancelled*.  *size* and *hdr*: the film's, as :func:`open_film` says.
    *made(i, path)* hears of each as it is ready.  Not *exact*: the nearest frame that is quick to get."""
    from concurrent.futures import ThreadPoolExecutor
    stamp = _stamp(path)

    def one(i):
        at, box = wanted[i]
        try:
            got = _frame(path, stamp, at, box, size, hdr, cancelled, exact)
        except (OSError, DraftError, clip_cut.CutError, subprocess.SubprocessError):
            got = ""
        if got:
            made(i, got)
        return got
    with ThreadPoolExecutor(READERS) as pool:
        return list(pool.map(one, range(len(wanted))))


def _frame(path, stamp, at, box, size, hdr, cancelled, exact):
    x, y, w, h = box
    name = _name(FORMAT, stamp, "%.3f" % at, ["%.5f" % v for v in box], STILL, exact)
    kept = os.path.join(cache_dir("frames"), name[:2], name + ".jpg")
    if os.path.isfile(kept):
        _touch(kept)
        return kept
    if cancelled():
        return ""
    chain = ["crop=iw*%.6f:ih*%.6f:iw*%.6f:ih*%.6f" % (w, h, x, y),
             "scale=%d:%d:flags=fast_bilinear" % _fit((size[0] * w, size[1] * h), STILL)]
    chain += (["format=yuv420p10le"] + film_picture.to_sdr(hdr) if hdr else []) + ["format=yuvj420p", "setsar=1"]
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    part = "%s.%d-%d.tmp.jpg" % (kept[:-4], os.getpid(), threading.get_ident())
    try:
        got = clip_cut._run(["-skip_loop_filter", "all"] + ([] if exact else ["-noaccurate_seek"]) + [
            "-ss", "%.3f" % at, "-i", os.path.abspath(path), "-map", "0:V:0", "-an", "-frames:v", "1",
            "-map_metadata", "-1", "-vf", ",".join(chain), "-q:v", "4", part], cancelled)
        if got is None or not got[0] or not os.path.getsize(part):
            return ""
        os.replace(part, kept)
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return kept


# ------------------------------------------------------------ the kept draft
def save_draft(project, data):
    """Keep the draft *data* in *project*'s folder; None forgets it."""
    path = os.path.join(project, DRAFT_FILE)
    if data is None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dict(data, format=1), f)
    replace_with_retry(tmp, path, attempts=3)                   # Windows refuses while a scanner has the old one open


def load_draft(project):
    """What :func:`save_draft` kept, or None."""
    try:
        with open(os.path.join(project, DRAFT_FILE), encoding="utf-8") as f:
            data = json.load(f)
        ok = data["format"] == 1 and isinstance(data["rows"], dict) and isinstance(data["songs"], dict)
        return data if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
