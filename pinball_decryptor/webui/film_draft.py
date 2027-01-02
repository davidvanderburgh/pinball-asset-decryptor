"""PAD-2468: the Replace Video tab's "Draft from a movie" window.

The user picks a movie, songs, or both.  A worker reads them (``core/film_draft.py``, ``core/song_draft.py``, and
``core/line_draft.py`` for the callouts, PAD-2654, ``core/film_music.py`` for the film's own music, PAD-2779) and the window lists a proposal for every slot, each to keep, change or
drop.  Nothing is anybody's replacement until "Use":
then the kept ones are cut at full quality and become the slots' picks, the clips as one Undo step.

Keys of the ``video`` namespace:

- ``film_draft``: the window: ``open``, ``step`` ("pick", "work", "review", "use"), what was picked, how far it is
- ``fd_rows``, ``fd_songs``, ``fd_lines``: the proposals; ``fd_left``: the slots without one, and why
- ``fd_keep``: ``{row: "keep" / "drop"}``; a row is a clip's slot, or "song:" or "line:" and a sound's
- ``fd_files``: ``{row: small clip or song to play}``, "" when it could not be made.  A line of the
  movie that was found by its words is "said:" and its number here.  A piece of the movie's music is there once its
  voices are out; one that still has talk in it becomes another proposal by itself
- ``fd_strip``: PAD-2562, the movie as a strip of film, or None.  ``tiles``: frames along it, None until made.
  ``scenes``: the pieces it is cut into, one for each of the first rows; they fly to their rows once and are gone
  (``draft_landed``).  ``pics``: ``{row: its scene's picture}``, shown until the row has its small clip

The draft goes on when the window is closed, and what was decided is kept in the project folder.
"""

import csv
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..core import clip_cut, film_draft, film_music, line_draft, picture_search, song_draft, video
from ..core.audio import detect_audio_info
from ..core.transcribe import CALLOUTS_CSV, CalloutsFile
from ..core.video_slots import pristine_slot
from . import compat, video_helpers as vh
from .job_dock import NOT_HERE, dock_of
from .tabs.base import rpc
from .video_undo import undoable

SONG, LINE, SAID = "song:", "line:", "said:"
FOUND = 300                     # lines of the movie a search shows
PREVIEWERS = 4                  # small clips made at once
CUTTERS = 3                     # full ones
FIRST_REEL = 60.0               # seconds of the movie's music in the first go, so that there is soon something to hear
TELL = 0.7                      # seconds between two lots of news for the page
QUALITY = 16                    # x264's crf of a full cut: no loss to see, a third of the size of crf 10
SCENES = 12                     # rows a scene of the strip flies to, at most: they are the ones in view
STRIP_WAIT = 3.0                # seconds the draft may wait for the strip's pictures when all else is done
SCENE_AROUND = 30.0             # seconds of film before and after the part in "Change"
KEEP, DROP = "keep", "drop"


class _Draft:
    """One project's draft: what the page is not shown."""

    def __init__(self, project):
        self.project = project
        self.film_path, self.songs = "", []
        self.film = None
        self.fmt = "mp4"
        self.rows, self.tunes, self.lines = {}, {}, {}      # row -> proposal
        self.heard = None                       # what is said in the movie (line_draft.hear)
        # the movie's music: its "track", "where" it plays (film_music.cues), the movie's "seconds", whether voices can be
        # taken out ("split"), and the parts that are in the game already ("used")
        self.music = None
        self.stop = threading.Event()           # set: the draft is gone, or its Cancel was pressed
        self.run = 0                            # a new number for every start, so an old one's news is dropped
        self.lock = threading.RLock()
        self.todo, self.first = [], []          # rows without a small clip; the ones on screen
        self.makers = 0
        self.reels, self.reeling, self.reeled = [], False, 0    # rows with the movie's music to make, by one thread
        self.news, self.told = {}, 0.0
        self.earlier = {}                       # the sounds' picks before the last Use, and
        self.took = 0                           # how many parts of the movie's music it took

    def halt(self):
        """Whatever is running for the draft stops, and its news is not heard any more."""
        with self.lock:
            self.stop.set()
            self.stop = threading.Event()
            self.run += 1
            self.makers = 0
            self.reeling = False

    def at(self, key):
        """The proposal of the row *key*, or None."""
        if key.startswith(SAID):
            said = self.heard["lines"][int(key[len(SAID):])] if self.heard else None
            return said and {"start": said[0], "end": said[1]}
        return (self.tunes if key.startswith(SONG) else self.lines if key.startswith(LINE) else self.rows).get(key)

    def every(self):
        return [*self.rows, *self.tunes, *self.lines]

    def queue(self, key):
        """The list of what is to be made that the row *key* belongs on."""
        return self.reels if (self.tunes.get(key) or {}).get("film") else self.todo


class FilmDraftMixin:
    _fd = None

    # ------------------------------------------------------------ what is shown
    def _fd_show(self, **values):
        self.set(film_draft={**(self.get("film_draft") or {}), **values})
        st = self.get("film_draft")
        if self._fd is not None and st.get("step") in ("work", "use"):
            dock_of(self).run("film", "Draft from a movie", "video", name=(st.get("film") or {}).get("name", ""),
                              pct=st.get("pct"), text=st.get("text", ""), reopen=self._fd_reopen)

    def _fd_reopen(self):
        """The dock's chip: the window again."""
        if self._fd_there() is None or not dock_of(self).show(self.ns):
            return NOT_HERE
        self._fd_show(open=True)
        return ""

    def _fd_blank(self):
        why, lines = picture_search.problem(), self._fd_audio() is not None and line_draft.offered(self.mfr)
        no_lines = line_draft.why_not() if lines else ""
        music = self._fd_audio() is not None and film_music.offered(self.mfr)
        no_music = film_music.why_not() if music else ""
        return {"open": True, "step": "pick", "film": None, "songs": [], "redo": False, "pct": 0, "text": "",
                "error": "", "note": "", "can_songs": self._fd_audio() is not None, "no_film": why,
                "download": 0 if why else picture_search.download_size(), "made": 0, "of": 0, "songs_back": "",
                "can_music": music, "no_music": no_music,
                "music_download": film_music.download_size() if music and not no_music else 0, "music_warn": "",
                "can_lines": lines, "no_lines": no_lines, "lines_download": line_draft.download_size() if lines and not no_lines else 0,
                "warn": "", "voices": []}

    @staticmethod
    def _fd_none():
        return dict(fd_rows=[], fd_songs=[], fd_lines=[], fd_left=[], fd_keep={}, fd_files={}, fd_strip=None)

    def _fd_audio(self):
        return self.window.service("audio") if song_draft.offered(self.mfr) else None

    def _fd_there(self):
        """The open draft, or None when the project it is for is not the tab's any more."""
        d = self._fd
        if d is not None and not vh.same_dir(d.project, self._cc_project()):
            self._fd_end()
            return None
        return d

    def _fd_end(self):
        """The draft goes: whatever it was doing stops.  What the project keeps of it stays."""
        d, self._fd = self._fd, None
        if d is None:
            return
        d.stop.set()
        self.set(film_draft=None, **self._fd_none())
        dock_of(self).gone("film")

    def _fd_post(self, d, run, fn, *args):
        """Run *fn* on the loop if the draft *d* is still on its start number *run*."""
        self.ctx.loop.post(lambda: self._fd is d and d.run == run and not d.stop.is_set() and fn(*args))

    # -------------------------------------------------------- opening, picking
    @rpc
    def draft_open(self, fmt="mp4"):
        """The window, as it was left: True when it opened."""
        if not film_draft.offered(self.mfr):
            return False
        if self._video_theme() > 1:
            compat.messagebox.showinfo("Draft from a movie", "Pick theme 1 first. A draft fills the project's own clips.")
            return False
        if not self._slots:
            compat.messagebox.showinfo("Draft from a movie", "Open a project folder with clips in it first.")
            return False
        self.stop_all_preview_playback()
        d = self._fd_there()
        if d is not None:
            self._fd_show(open=True)
            return True
        d = self._fd = _Draft(self._cc_project())
        d.fmt = "webm" if fmt == "webm" else "mp4"
        self.set(film_draft=self._fd_blank(), **self._fd_none())
        kept = film_draft.load_draft(d.project)
        if kept:
            self._fd_restore(d, kept)
        return True

    @rpc
    def draft_hide(self):
        """The window closed.  A draft that is being made, or was, goes on and stays."""
        d = self._fd_there()
        if d is not None:
            if (self.get("film_draft") or {}).get("step") == "pick":
                self._fd_end()
            else:
                self._fd_show(open=False, note="")
        return True

    @rpc
    def draft_pick_film(self):
        d = self._fd_there()
        if d is None:
            return False
        path = self.window.ask_open("film_draft", "Choose a movie", film_draft.FILETYPES)
        if not path or self._fd is not d:
            return False
        path = os.path.normpath(path)
        self._fd_show(film={"name": os.path.basename(path), "path": path, "seconds": 0}, error="")
        d.film_path = path
        run = d.run

        def _look():
            info = video.detect_video_info(path)
            seconds = (info.duration if info else 0) or 0
            self._fd_post(d, run, lambda: d.film_path == path and self._fd_show(
                film={"name": os.path.basename(path), "path": path, "seconds": seconds}))
        threading.Thread(target=_look, daemon=True, name="pad-draft-film").start()
        return True

    @rpc
    def draft_pick_songs(self):
        d = self._fd_there()
        if d is None:
            return False
        got = self.window.ask_open("song_draft", "Choose the songs", song_draft.FILETYPES, multiple=True)
        if not got or self._fd is not d:
            return False
        for p in ([got] if isinstance(got, str) else got):
            p = os.path.normpath(p)
            if p not in d.songs:
                d.songs.append(p)
        self._fd_show(songs=[{"name": os.path.basename(p), "path": p} for p in d.songs], error="")
        return True

    @rpc
    def draft_unpick(self, path):
        """Take the movie or a song off the list again."""
        d = self._fd_there()
        if d is None:
            return False
        if path == d.film_path:
            d.film_path = ""
            self._fd_show(film=None, error="")
        else:
            d.songs = [p for p in d.songs if p != path]
            self._fd_show(songs=[{"name": os.path.basename(p), "path": p} for p in d.songs], error="")
        return True

    # ------------------------------------------------------------- the draft
    def _fd_slots(self, redo):
        """``([(rel, slot, stock file)], [left out])`` of the list as it is now."""
        take, left = [], []
        for s in self._slots:
            rel = s.rel_path
            stock = self._stock_path(rel)
            if rel in self._m_virtual:
                left.append([rel, "mode"])
            elif not redo and (self._assign.get(rel) or rel in self._missing or stock):
                left.append([rel, "replaced"])
            else:
                take.append((rel, pristine_slot(s, stock), stock or s.abs_path))
        return take, left

    @rpc
    def draft_start(self, redo=False, clips=True, lines=True, music=True):
        """Make the draft: True when it started, or why not.  *clips*, *lines* and *music*: what the movie is to be read
        for."""
        d = self._fd_there()
        if d is None:
            return False
        if not d.film_path and not d.songs:
            return "Choose a movie or some songs first."
        shown = self.get("film_draft") or {}
        clips = bool(clips and d.film_path and not shown.get("no_film"))
        lines = bool(lines and d.film_path and shown.get("can_lines") and not shown.get("no_lines"))
        music = bool(music and d.film_path and shown.get("can_music") and not shown.get("no_music"))
        if not clips and not lines and not music and not d.songs:
            return "Tick what the movie is for first: the clips, the callouts or the music."
        d.halt()
        slots, left = self._fd_slots(redo) if clips else ([], [])
        if clips and not slots and not d.songs and not lines and not music:
            return "Every clip has a replacement already. Tick the box to draft those too."
        self._fd_show(step="work", pct=0, text="Getting ready…", error="", note="", warn="", music_warn="", voices=[], redo=bool(redo),
                      clips=clips, lines=lines, music=music)
        self.set(**self._fd_none())
        with d.lock:
            d.todo, d.news, d.rows, d.tunes, d.lines, d.heard, d.reels, d.music = [], {}, {}, {}, {}, None, [], None
        threading.Thread(target=self._fd_work, args=(d, d.run, d.stop, slots, left, bool(redo), bool(slots), lines, music), daemon=True,
                         name="pad-draft").start()
        return True

    @rpc
    def draft_cancel(self):
        """Stop what is running.  A draft being made goes back to the start; full cuts being made are dropped."""
        d = self._fd_there()
        if d is None:
            return False
        step = (self.get("film_draft") or {}).get("step")
        if step not in ("work", "use"):
            return False
        d.halt()
        dock_of(self).gone("film")
        if step == "work":
            self._fd_show(step="pick", pct=0, text="")
            self.set(fd_strip=None)
        else:
            self._fd_show(step="review", pct=0, text="", note="Stopped. Nothing was changed.")
            self._fd_makers(d)
        return True

    @rpc
    def draft_restart(self):
        """Forget this draft and start another."""
        d = self._fd_there()
        if d is None:
            return False
        film, songs = d.film_path, d.songs
        try:
            film_draft.save_draft(d.project, None)
        except OSError:
            pass
        self._fd_end()
        self._fd = d = _Draft(self._cc_project())
        d.film_path, d.songs = (film if os.path.isfile(film) else ""), [p for p in songs if os.path.isfile(p)]
        self.set(film_draft={**self._fd_blank(),
                             "film": {"name": os.path.basename(film), "path": film, "seconds": 0} if d.film_path else None,
                             "songs": [{"name": os.path.basename(p), "path": p} for p in d.songs]})
        return True

    def _fd_work(self, d, run, stop, slots, left, redo, clips_on, lines_on, music_on):
        """The worker behind Start."""
        said = [0.0, ""]
        share = {"clips": 9.0 * clips_on, "lines": 3.0 * lines_on,
                 "songs": 2.0 if music_on else 1.0 * bool(d.songs)}     # of the time it takes
        whole, start = sum(share.values()) or 1.0, 0.0
        for k, v in share.items():
            share[k], start = (start / whole, v / whole), start + v

        def tell(part, text):
            now = time.monotonic()
            if now - said[0] >= 0.3 or text != said[1]:
                said[:] = [now, text]
                self._fd_post(d, run, lambda: self._fd_show(pct=round(100 * part), text=text))

        def part(what):
            first, long = share[what]
            return lambda v, t: tell(first + long * v, t)
        try:
            film, clips, got, strip = None, [], {}, None
            if clips_on:
                film, clips, got, strip = self._fd_clips(d, run, stop, slots, left, part("clips"))
            talk = None
            if lines_on:
                try:
                    talk = self._fd_talk(d, stop, redo, left, part("lines"))
                except film_draft.DraftError as e:
                    if not clips and not d.songs and not music_on:
                        raise
                    talk = {"warn": "There are no lines for the callouts. %s" % e}      # the rest of the draft is good
            tuned = None
            if d.songs or music_on:
                try:
                    tuned = self._fd_tunes(d, stop, redo, left, part("songs"), music_on)
                except film_draft.DraftError as e:
                    if not music_on or not clips and not (talk or {}).get("calls"):
                        raise
                    tuned = {"warn": "There is nothing for the game's music. %s" % e}
            film_draft.trim_cache()
            self._fd_post(d, run, self._fd_ready, d, film, clips, got, tuned, left, strip, talk)
        except (film_draft.Cancelled, picture_search.Cancelled):
            pass
        except Exception as e:                                  # noqa: BLE001
            why = str(e) or e.__class__.__name__
            if not isinstance(e, (film_draft.DraftError, picture_search.SearchError)):
                self.ctx.loop.post(self.log, "Draft from a movie failed: %r" % e, "error")
                why = "The draft could not be made: " + why

            def failed():
                self._fd_show(step="pick", pct=0, text="", error=why)               # closed: the dock's chip is red
                dock_of(self).end("film", failed=True)
                self.set(fd_strip=None)
            self._fd_post(d, run, failed)

    def _fd_clips(self, d, run, stop, slots, left, tell):
        """``(film, clips, proposals, strip)``; the clips that cannot have one go on *left*."""
        def fetched(done, total):
            if total > 1:
                tell(0.0, "Downloading the picture model: %d of %d MB" % (done // 1000000, total // 1000000))
        files = picture_search.ensure(fetched, stop.is_set)
        tell(0.0, "Reading the movie and the game's clips…")

        def one(item):
            rel, slot, path = item
            info = slot.info or video.detect_video_info(path)
            return rel, path, info
        clips, more = [], {}
        with ThreadPoolExecutor(6) as pool:
            for rel, path, info in pool.map(one, slots):
                if info is None or not info.width or not info.duration:
                    left.append([rel, "unreadable"])
                elif info.has_alpha:
                    left.append([rel, "clear"])
                else:
                    clips.append(film_draft.Clip(rel, path, info.duration, (info.width, info.height)))
                    more[rel] = bool(info.has_audio)
        if stop.is_set():
            raise film_draft.Cancelled()
        tiles, taking = [None] * film_draft.TILES, []

        def opened(*about):
            taking.append(threading.Thread(target=self._fd_tiles, args=(d, run, stop, tiles) + about, daemon=True,
                                           name="pad-draft-strip"))
            taking[0].start()
        film = film_draft.look(d.film_path, clips, files, stop.is_set, lambda a, b: tell(
            0.92 * (0.8 * a + 0.2 * b), "Reading the movie and the game's clips…"), opened,
            lambda text: self.ctx.loop.post(self.log, "Draft from a movie: " + text))
        left += [[c.rel, c.why] for c in clips if c.why]
        got = film_draft.propose(film, clips, stop.is_set, lambda v: tell(0.92 + 0.08 * v, "Matching the clips…"))
        for c in clips:
            c.sound = more[c.rel]
        return film, clips, got, self._fd_scenes(film, clips, got, stop, tiles, taking)

    def _fd_tiles(self, d, run, stop, tiles, seconds, size, box, hdr):
        """Put frames along the movie in *tiles*, and show each as it is ready.  The draft does without what fails."""
        def show():
            if (self.get("film_draft") or {}).get("step") == "work":
                self.set(fd_strip={"tiles": list(tiles), "scenes": [], "pics": {}})

        def made(i, path):
            tiles[i] = path
            self._fd_post(d, run, show)
        try:
            film_draft.frames(d.film_path, [(t, box) for t in film_draft.tile_times(seconds)], size, hdr, stop.is_set,
                              made, exact=False)
        except Exception:                                       # noqa: BLE001 - only the picture of the draft
            pass

    @staticmethod
    def _fd_scenes(film, clips, got, stop, tiles, taking):
        """The ``fd_strip`` of the finished draft, or None: the scenes of the first rows, each with its picture."""
        rows = [c for c in clips if c.rel in got][:SCENES]
        ends = time.monotonic() + STRIP_WAIT

        def halted():
            return stop.is_set() or time.monotonic() > ends
        try:
            made = film_draft.frames(film.path, [(got[c.rel]["start"], film.box_for(c.size)) for c in rows], film.size,
                                     film.hdr, halted)
            pics = {c.rel: path for c, path in zip(rows, made) if path}
            for t in taking:
                t.join(max(0.0, ends - time.monotonic()))
            scenes = film_draft.scenes(film, [(rel, got[rel]["start"]) for rel in pics])
        except Exception:                                       # noqa: BLE001 - only the picture of the draft
            return None
        if stop.is_set():
            raise film_draft.Cancelled()
        return {"tiles": list(tiles), "scenes": scenes, "pics": pics} if scenes else None

    def _fd_tunes(self, d, stop, redo, left, tell, film):
        """The music of the game, as :meth:`_fd_ready` takes it: from the user's songs, and with *film* from the movie's own
        music.  With both, the movie gives what it has for a whole tune and the songs the rest."""
        tell(0.0, "Waiting for the Audio tab's list…")
        slots = self._fd_sounds(d, stop, redo, left, ("music",), SONG)
        if not slots:
            raise film_draft.DraftError("All of the game's music has a replacement already." if any(
                r[0].startswith(SONG) for r in left) else "This project has no music PAD can find.")
        heard, n, first = [], [0], 0.55 * bool(film)
        every = [(p, p) for p in d.songs] + [(path, rel) for rel, path in slots]

        def hear(item):
            if stop.is_set():
                return None
            got = song_draft.listen(item[0], item[1], stop.is_set)
            n[0] += 1
            tell(first + (0.9 - first) * n[0] / len(every), "Listening to the songs…" if d.songs else "Listening to the game's music…")
            return got
        reel, warn, split = None, "", True
        if film:
            try:
                split = film_music.ready(stop.is_set, lambda text: tell(0.0, text), lambda *a: self.ctx.loop.post(self.log, *a))
                reel = film_music.hear(d.film_path, video.probe_video_duration(d.film_path) or 0.0, stop.is_set,
                                       lambda v: tell(first * v, "Finding the music in the movie…"))
            except film_draft.DraftError as e:
                if not d.songs:
                    raise
                warn = "The music comes from your songs only. %s" % e
        with ThreadPoolExecutor(4) as pool:
            heard = list(pool.map(hear, every))
        if stop.is_set():
            raise film_draft.Cancelled()
        songs, tunes = [s for s in heard[:len(d.songs)] if s], [s for s in heard[len(d.songs):] if s]
        if not songs and reel is None:
            raise film_draft.DraftError("None of the songs could be read.")
        silent = {rel for rel, _path in slots} - {s.name for s in tunes}
        left += [[SONG + rel, "blank"] for rel in sorted(silent)]
        rows, matching = {}, lambda v: tell(0.9 + 0.1 * v, "Matching the music…")
        if reel is not None:
            try:
                rows = film_music.propose(tunes, reel, split, bool(songs), stop.is_set, matching)
            except film_draft.DraftError as e:
                if not songs:
                    raise
                warn = "The music comes from your songs only. %s" % e
        if songs:
            for name, r in song_draft.propose([t for t in tunes if t.name in rows], songs, stop.is_set).items():
                rows[name]["others"].append([r["song"], r["start"], r["end"], r["like"]])       # after the movie's: a song
            rows.update(song_draft.propose([t for t in tunes if t.name not in rows], songs, stop.is_set, matching))
        left += [[SONG + t.name, "nomusic"] for t in tunes if t.name not in rows]
        if reel is not None and not split:
            warn = warn or "PAD cannot take voices out on this computer, so it used only music nobody talks over."
        return {"tunes": tunes, "rows": rows, "warn": warn, "music": reel and {
            "track": reel.track, "where": film_music.cues(reel, split), "seconds": reel.seconds, "split": split, "used": []}}

    def _fd_talk(self, d, stop, redo, left, tell):
        """The lines of the movie for the game's callouts, as :meth:`_fd_ready` takes them."""
        tell(0.0, "Waiting for the Audio tab's list…")
        self._fd_audio_list(d, stop)            # a transcript finds its sounds in that list
        written = self._fd_written()
        slots = self._fd_sounds(d, stop, redo, left, ("callouts", "other"), LINE, written)
        if not slots:
            raise film_draft.DraftError("Every callout has a replacement already." if any(
                r[0].startswith(LINE) for r in left) else "This project has no callouts PAD can find.")
        audio = self._fd_audio()
        known = self.ctx.loop.call(lambda: {rel for rel, _path in slots if audio._cats.get(rel) == "callouts"})

        def long(slot):
            info = None if stop.is_set() else detect_audio_info(slot[1])
            return info.duration if info else 0.0
        with ThreadPoolExecutor(8) as pool:
            seconds = list(pool.map(long, slots))
        words = [w if sure and rel in written else "" for (rel, _path), (w, sure) in zip(
            slots, self.ctx.loop.call(audio._vg_words, [rel for rel, _path in slots]))]     # else the name may say what it is
        film_long = video.probe_video_duration(d.film_path) or 0.0
        with line_draft.Ears(lambda text: tell(0.0, text), lambda *a: self.ctx.loop.post(self.log, *a), stop.is_set) as ears:
            heard = line_draft.hear(d.film_path, film_long, ears, stop.is_set, lambda v, t: tell(0.4 * v, t),
                                    lambda *a: self.ctx.loop.post(self.log, *a))
            dumb = [i for i, w in enumerate(words) if not w and seconds[i] and (
                slots[i][0] in known or seconds[i] <= line_draft.CALLOUT_LONGEST)]
            for i, (w, sure) in zip(dumb, line_draft.callout_words([slots[i][1] for i in dumb], ears, stop.is_set, lambda v: tell(
                    0.4 + 0.55 * v, "Listening to the game's callouts…"))):
                words[i] = w if slots[i][0] in known or sure >= line_draft.SPEAKS else ""
        calls, stock = [], {}
        for (rel, path), sec, w in zip(slots, seconds, words):
            if sec and w:
                calls.append(line_draft.Callout(rel, sec, w))
                stock[rel] = path
            elif rel in known:
                left.append([LINE + rel, "wordless" if sec else "unreadable"])
        if not calls:
            raise film_draft.DraftError("PAD heard no words in the game's sounds.")
        got = line_draft.propose(calls, heard["lines"], stop.is_set, lambda v: tell(0.95 + 0.05 * v, "Matching the callouts…"))
        return {"heard": heard, "calls": calls, "stock": stock, "got": got, "warn": line_draft.warning(heard)}

    def _fd_written(self):
        """The sounds a transcript (callouts.csv) tells about, speech or not."""
        path = os.path.join(self._cc_project(), CALLOUTS_CSV)

        def read():
            got = CalloutsFile(path)
            find = self._fd_audio()._callout_finder(got)
            return {find(row) for row in got.rows} - {None}
        try:
            return self.ctx.loop.call(read) if os.path.isfile(path) else set()
        except (OSError, ValueError, csv.Error):
            return set()

    def _fd_sounds(self, d, stop, redo, left, kinds, mark, written=()):
        """``[(slot, stock file)]`` of the sounds of some *kinds*, once the Audio tab has read this project.  *mark*: what
        their rows start with.  "other" is what nobody has sorted yet: not a sound that is in *written*, and none is *left*."""
        audio, listed = self._fd_audio_list(d, stop)

        def sounds():
            key, out = audio._cat_key_fn(), []
            for s in audio._slots:
                rel = s.rel_path
                kind = key(s)
                if kind not in kinds or kind == "other" and rel in written or rel in audio._foreign or (audio._uses and audio._uses.get(rel) == []):
                    continue
                if not redo and (audio._assign.get(rel) or rel in audio._missing or audio._changed_on_disk(rel)):
                    if kind != "other":
                        left.append([mark + rel, "replaced"])
                elif mark == LINE and audio._variants.get(rel):
                    if kind != "other":
                        left.append([mark + rel, "takes"])
                else:
                    out.append((rel, audio._stock_path(rel) or s.abs_path))
            return out
        # the tab reads the lengths after it lists the sounds, and a long one counts as music
        with ThreadPoolExecutor(8) as pool:
            infos = list(pool.map(lambda s: s.info or (None if stop.is_set() else detect_audio_info(s.abs_path)), listed))
        for s, info in zip(listed, infos):
            s.info = s.info or info
        return self.ctx.loop.call(sounds)

    def _fd_audio_list(self, d, stop):
        """``(the Audio tab, its sounds)``, once it has read this project; asks it to when nobody has."""
        audio = self._fd_audio()
        if audio is None:
            raise film_draft.DraftError("This game's sounds cannot be replaced here.")
        ends, asked = time.monotonic() + 600, [False]

        def there():
            if vh.same_dir(audio._scan_dir or "", d.project) and not audio._scanning:
                return list(audio._slots)
            if not audio._scanning and not asked[0]:
                asked[0] = True
                audio.scan()
            return None
        while not stop.is_set():
            listed = self.ctx.loop.call(there)
            if listed is not None:
                return audio, listed
            if time.monotonic() > ends:
                raise film_draft.DraftError("The Audio tab could not read this project's sounds.")
            stop.wait(0.5)
        raise film_draft.Cancelled()

    def _fd_ready(self, d, film, clips, got, tuned, left, strip=None, talk=None):
        d.film = film
        if film is not None:
            self._fd_show(film={"name": os.path.basename(film.path), "path": film.path, "seconds": film.seconds})
        talk = talk or {}
        d.heard, d.lines = talk.get("heard"), {}
        for c in talk.get("calls") or ():
            row = talk["got"][c.rel]
            d.lines[LINE + c.rel] = self._fd_line(d, {
                **row, "n": 0, "stock": talk["stock"][c.rel], "seconds": c.seconds, "words": c.words,
                "others": [[row["i"], row["j"], row["like"]]] + row["others"]})
        tuned = tuned or {}
        songs, d.music = tuned.get("rows") or {}, tuned.get("music")
        for w in (talk.get("warn"), tuned.get("warn")):
            if w:
                self.log("Draft from a movie: " + w, "warning")
        self._fd_show(warn=talk.get("warn", ""), music_warn=tuned.get("warn", ""), voices=self._fd_voices(d))
        by = {c.rel: c for c in clips}
        d.rows = {rel: {**got[rel], "n": 0, "stock": by[rel].path, "seconds": by[rel].seconds, "size": list(by[rel].size),
                        "sound": by[rel].sound} for rel in self._by_rel if rel in got}
        for row in d.rows.values():
            row["others"] = [[row["start"], row["like"]]] + row["others"]
        audio = self._fd_audio()
        at = {t.name: t for t in tuned.get("tunes") or () if t.name in songs}
        d.tunes = {}
        for rel in at:
            row = songs[rel]
            slot = audio._by_rel.get(rel) if audio is not None else None
            stock = (audio._stock_path(rel) or (slot.abs_path if slot else "")) if audio is not None else ""
            d.tunes[SONG + rel] = {**row, "n": 0, "stock": stock, "seconds": at[rel].seconds, "others":
                                   [[row["song"], row["start"], row["end"], row["like"]]] + row["others"]}
        self.set(fd_left=left, fd_strip=strip)
        self._fd_review(d, {})
        self._fd_keep_draft(d)
        n = len(d.rows)
        said = []
        if film is not None:
            said.append("%d of %d clips" % (n, n + sum(1 for r in left if not r[0].startswith((SONG, LINE)) and r[1] != "replaced")))
        if d.lines:
            said.append("%d callouts" % len(d.lines))
        if d.tunes:
            said.append("%d of the music's sounds" % len(d.tunes))
        self.log("Draft from a movie: %s have a proposal." % (" and ".join(said) or "no slots"), "success")

    @staticmethod
    def _fd_line(d, row):
        """The callout's *row* with what its lines i to j are in the movie."""
        lines, i, j = d.heard["lines"], row["i"], row["j"]
        start, end = lines[i][0], lines[j][1]
        row.update(start=start, end=end, film_words=line_draft.joined(lines, i, j), voice=line_draft.voice_of(lines, i, j),
                   sure=line_draft.sure(row["like"], end - start, row["seconds"]))
        return row

    @staticmethod
    def _fd_voices(d):
        """``[[voice, how many lines]]`` of the movie, the one with the most first."""
        count = {}
        for line in d.heard["lines"] if d.heard else ():
            count[line[3]] = count.get(line[3], 0) + 1
        return [[v, count[v]] for v in sorted(count) if v]

    def _fd_restore(self, d, kept):
        """The draft this project keeps, as far as its slots and files are still there."""
        try:
            path = kept.get("film") or ""
            if path and os.path.isfile(path):
                d.film_path = path
                d.film = film_draft.Film.from_head(path, kept["head"]) if kept.get("head") else None
                d.heard, d.music = kept.get("heard"), kept.get("music")
                d.lines = {k: self._fd_line(d, dict(row, sure="")) | {"sure": row["sure"]}
                           for k, row in (kept.get("lines") or {}).items() if os.path.isfile(row["stock"])}
                d.rows = {rel: row for rel, row in kept["rows"].items()
                          if rel in self._by_rel and os.path.isfile(row["stock"])}
            d.songs = [p for p in kept.get("picked") or [] if os.path.isfile(p)]
            d.tunes = {k: row for k, row in kept["songs"].items()
                       if os.path.isfile(row["song"]) and os.path.isfile(row["stock"]) and (d.music or not row.get("film"))}
            if not d.every():
                if path and not os.path.isfile(path) and (kept["rows"] or kept.get("lines") or kept.get("music")):
                    self._fd_show(error="This project has a draft from %s, but the movie is not where it was. Put it "
                                        "back, or choose a movie to start another draft." % os.path.basename(path))
                return
            keep = {k: v for k, v in (kept.get("keep") or {}).items() if d.at(k)}
            self._fd_show(film={"name": os.path.basename(path), "path": path,
                                "seconds": d.film.seconds if d.film else (d.heard or d.music)["seconds"]} if d.film or d.heard or d.music else None,
                          warn=line_draft.warning(d.heard) if d.heard else "", voices=self._fd_voices(d),
                          songs=[{"name": os.path.basename(p), "path": p} for p in d.songs])
            self.set(fd_left=[r for r in kept.get("left") or []])
            self._fd_review(d, keep)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):       # damaged: the pick step is there already
            d.film_path, d.songs, d.film, d.rows, d.tunes, d.lines, d.heard, d.music = "", [], None, {}, {}, {}, None, None
            self.set(film_draft=self._fd_blank(), fd_left=[])

    def _fd_keep_draft(self, d):
        """Keep the draft and what was decided in the project folder."""
        try:
            film_draft.save_draft(d.project, {
                "film": d.film_path if d.film or d.heard or d.music else "", "music": d.music, "lines": d.lines, "heard": d.heard, "head": d.film.head() if d.film else None, "picked": d.songs,
                "rows": d.rows, "songs": d.tunes, "keep": self.get("fd_keep") or {}, "left": self.get("fd_left") or []}
                if d.every() else None)
        except OSError as e:
            self.log("The draft could not be kept in the project folder: %s" % (e.strerror or e), "warning")

    def _fd_later(self, d):
        """Keep the draft a moment from now: many rows are decided one after the other."""
        if not getattr(d, "due", False):
            d.due = True

            def _now():
                d.due = False
                if self._fd is d:
                    self._fd_keep_draft(d)
            self.ctx.loop.after(1500, _now)

    @staticmethod
    def _fd_row(key, row):
        """A proposal as the page gets it."""
        out = {"key": key, "name": os.path.splitext(os.path.basename(key))[0], "stock": row["stock"],
               "seconds": row["seconds"], "sure": row["sure"], "start": row["start"], "end": row["end"], "n": row["n"],
               "of": len(row["others"])}
        if "song" in row:
            out.update(song=row["song"], song_name=os.path.splitext(os.path.basename(row["song"]))[0], film=bool(row.get("film")),
                       repeat=bool(row.get("film")) and row["end"] - row["start"] < row["seconds"] - 0.05)
        elif "words" in row:
            out.update(words=row["words"], film_words=row["film_words"], voice=row["voice"])
        else:
            out.update(w=row["size"][0], h=row["size"][1], sound=row["sound"])
        return out

    def _fd_publish(self, d, key=None):
        """Show the proposals: all, or the list the row *key* is in."""
        for name, rows in (("fd_rows", d.rows), ("fd_songs", d.tunes), ("fd_lines", d.lines)):
            if key is None or key in rows:
                self.set(**{name: [self._fd_row(k, r) for k, r in rows.items()]})

    def _fd_review(self, d, keep):
        self._fd_publish(d)
        self.set(fd_keep=keep, fd_files={})
        with d.lock:
            d.reels, d.reeled = [k for k, r in d.tunes.items() if r.get("film")], 0
            d.todo = list(d.rows) + [k for k in d.tunes if k not in d.reels]    # a line is quick to cut: it is when it is looked at
            d.news = {}
        self._fd_show(step="review", pct=0, text="", error="", made=0, of=len(d.todo) + len(d.reels), reel=bool(d.music))
        dock_of(self).end("film")
        self._fd_makers(d)

    # ------------------------------------------------------- the small clips
    def _fd_makers(self, d):
        """Enough threads to make the small clips that are left."""
        with d.lock:
            want = min(PREVIEWERS, len(d.todo)) - d.makers
            d.makers += max(0, want)
            reel = bool(d.reels) and not d.reeling
            d.reeling = d.reeling or reel
        for _ in range(want):
            threading.Thread(target=self._fd_make, args=(d, d.run, d.stop), daemon=True, name="pad-draft-clip").start()
        if reel:
            threading.Thread(target=self._fd_reel, args=(d, d.run, d.stop), daemon=True, name="pad-draft-music").start()

    # ---- the movie's music: its voices are taken out of many rows in one go
    def _fd_reel(self, d, run, stop):
        """Make the rows on ``d.reels``, those on screen first."""
        while not stop.is_set():
            with d.lock:
                there = {k for k in d.reels if k in d.tunes}
                keys = [k for k in d.first if k in there]
                keys += [k for k in d.reels if k in there and k not in keys]
                if not keys:
                    d.reels = []
                    if d.run == run:
                        d.reeling = False
                    return
                rows = self._fd_batch({k: dict(d.tunes[k]) for k in keys}, film_music.BATCH if d.reeled else FIRST_REEL)
                d.reels = [k for k in d.reels if k in there and k not in rows]
                d.reeled += 1
            try:
                got = film_music.make_batch(d.film_path, d.music["track"], rows, d.music["split"], stop.is_set)
            except film_draft.Cancelled:
                with d.lock:
                    d.reels[:0] = [k for k in rows if k not in d.reels]
                return
            except Exception as e:                              # noqa: BLE001 - shown on its rows
                self.ctx.loop.post(self.log, "Draft from a movie: some of the movie's music could not be made: %s" % (
                    str(e) or e.__class__.__name__), "error")
                got = {k: ("", "") for k in rows}
            self.ctx.loop.post(self._fd_reeled, d, rows, got)

    @staticmethod
    def _fd_batch(rows, most):
        """The first of *rows*, *most* seconds of film together."""
        out, long = {}, 0.0
        for k, r in rows.items():
            long += r["end"] - r["start"]
            if out and long > most:
                break
            out[k] = r
        return out

    def _fd_reeled(self, d, rows, got):
        """The movie's music for *rows* is made: shown where it is good, else the row gets another part of the movie."""
        if self._fd is not d:
            return
        if self._fd_busy():                                     # "Use" has the rows now: looked at again after it
            with d.lock:
                d.reels[:0] = [k for k in rows if k in d.tunes and k not in d.reels]
            return
        files, lost = {}, False
        for k, (path, wrong) in got.items():
            now, r = d.tunes.get(k), rows[k]
            if now is None or (now["song"], now["start"], now["end"]) != (r["song"], r["start"], r["end"]):
                continue                                        # it was changed meanwhile, and is on the list again
            if not self._fd_good(d, k, wrong):
                if k in d.tunes:
                    self._fd_again(d, k)
                lost = lost or k not in d.tunes
                continue
            files[k] = path
        if files:
            files = {**(self.get("fd_files") or {}), **files}
            self.set(fd_files=files)
        if files or lost:
            self._fd_publish(d, next(iter(rows)) if not lost else None)
            self._fd_show(made=self._fd_made(self.get("fd_files") or {}), of=len(d.rows) + len(d.tunes))

    def _fd_good(self, d, key, wrong):
        """Whether the row *key* stays as it is, *wrong* being what :func:`film_music.make_batch` says of it.  Else it has
        another part of the movie now, or is gone when there is none nobody talks over."""
        row = d.tunes[key]
        if not wrong or row["sure"] == "own":
            return True
        row.setdefault("bad", []).append(row["start"])
        if self._fd_turn(d, key):
            return False
        if wrong == film_music.QUIET:
            row["sure"] = film_draft.WEAK
            return True
        d.tunes.pop(key)
        keep = dict(self.get("fd_keep") or {})
        keep.pop(key, None)
        self.set(fd_keep=keep, fd_left=(self.get("fd_left") or []) + [[key, "nomusic"]])
        self._fd_later(d)
        return False

    def _fd_taken(self, d, key):
        """The parts of the movie's music that are another row's than *key*'s, or in the game."""
        keep = self.get("fd_keep") or {}
        return [tuple(p) for p in d.music["used"]] + [(r["start"], r["end"]) for k, r in d.tunes.items()
                                                      if r.get("film") and k != key and keep.get(k) != DROP]

    def _fd_turn(self, d, key):
        """Give the music row *key* its next proposal: whether there is one.  A part of the movie that is another row's, or
        was no good, is passed over."""
        row, taken = d.tunes[key], self._fd_taken(d, key) if d.music else []
        for step in range(1, len(row["others"])):
            n = (row["n"] + step) % len(row["others"])
            song, start, end, like = row["others"][n]
            film = bool(d.music) and song == d.film_path
            if film and (start in row.get("bad", ()) or any(start < b and end > a for a, b in taken)):
                continue
            row.update(n=n, song=song, start=start, end=end, like=like, film=film, sure=song_draft.sure(-like))
            return True
        return False

    def _fd_next(self, d):
        """The next row to make: the ones on screen come first."""
        with d.lock:
            if not d.todo:
                return None
            there = set(d.todo)
            key = next((k for k in d.first if k in there), d.todo[0])
            d.todo.remove(key)
            return key

    def _fd_make(self, d, run, stop):
        try:
            while not stop.is_set():
                key = self._fd_next(d)
                if key is None:
                    return
                row = d.at(key)
                if row is None:
                    continue
                at = (row["start"], row["end"], row.get("song"), row.get("box"))
                try:
                    if key.startswith(SONG):
                        path = song_draft.preview(row["song"], row["start"], row["end"], stop.is_set)
                    elif key.startswith((LINE, SAID)):
                        path = line_draft.preview(d.film_path, d.heard["track"], row["start"], row["end"], stop.is_set)
                    else:
                        path = film_draft.preview(d.film, row["start"], row["end"] - row["start"], tuple(row["size"]),
                                                  d.fmt, stop.is_set, row.get("box"))
                except Exception:                               # noqa: BLE001 - shown on its row
                    path = ""
                if path is None:                                # stopped half way: it is still to do
                    with d.lock:
                        d.todo.insert(0, key)
                    return
                now = d.at(key)
                if now is None or at != (now["start"], now["end"], now.get("song"), now.get("box")):
                    continue                                    # it was changed meanwhile, and is on the list again
                with d.lock:
                    d.news[key] = path
                    tell = len(d.news) == 1
                if tell:
                    self.ctx.loop.after(0 if time.monotonic() - d.told > TELL else int(TELL * 1000), self._fd_tell, d)
        finally:
            with d.lock:
                if d.run == run:
                    d.makers -= 1

    def _fd_tell(self, d):
        with d.lock:
            news, d.news = d.news, {}
        if self._fd is not d or not news:
            return
        d.told = time.monotonic()
        files = {**(self.get("fd_files") or {}), **news}
        self.set(fd_files=files)
        self._fd_show(made=self._fd_made(files))

    @staticmethod
    def _fd_made(files):
        return sum(1 for k in files if not k.startswith((LINE, SAID)))

    def _fd_want(self, d, keys):
        """Cut the lines *keys* that are not cut yet."""
        files = self.get("fd_files") or {}
        with d.lock:
            new = [k for k in keys if k not in files and k not in d.news and k not in d.todo and d.at(k)]
            d.todo[:0] = new
        if new and not self._fd_busy():
            self._fd_makers(d)

    def _fd_again(self, d, key):
        """The row *key* is another proposal now: its small clip is made first."""
        files = dict(self.get("fd_files") or {})
        files.pop(key, None)
        with d.lock:
            d.news.pop(key, None)
            if key in d.todo:
                d.todo.remove(key)
            if key in d.reels:
                d.reels.remove(key)
            d.queue(key).insert(0, key)
            d.first = [key] + [k for k in d.first if k != key]
        self.set(fd_files=files)
        strip = self.get("fd_strip")
        if strip and key in strip["pics"]:                      # the picture of the other proposal
            self.set(fd_strip={**strip, "pics": {k: v for k, v in strip["pics"].items() if k != key}})
        self._fd_publish(d, key)
        self._fd_makers(d)
        self._fd_later(d)

    @rpc
    def draft_seen(self, keys):
        """The rows on screen: theirs are made first."""
        d = self._fd_there()
        if d is not None and isinstance(keys, list):
            with d.lock:
                d.first = [k for k in keys if isinstance(k, str)][:200]
            self._fd_want(d, [k for k in d.first if k in d.lines])
        return True

    @rpc
    def draft_landed(self):
        """The scenes are in their rows: they do not fly again."""
        strip = self._fd_there() is not None and self.get("fd_strip")
        if strip and strip["scenes"]:
            self.set(fd_strip={**strip, "tiles": [], "scenes": []})
        return True

    @rpc
    def draft_stock(self, key, fmt="mp4"):
        """The page cannot play the game's own clip as it is: a copy it can play, or None."""
        d = self._fd_there()
        row = d and d.at(key)
        if not row:
            return False

        def put(fields):
            if self._fd is d:
                self._fd_show(stock={**((self.get("film_draft") or {}).get("stock") or {}), key: fields["proxy"] or ""})
        self._proxy_async(row["stock"], fmt, lambda fields: self.ctx.loop.post(put, fields))
        return True

    # ------------------------------------------------------------- deciding
    def _fd_busy(self):
        return (self.get("film_draft") or {}).get("step") != "review"

    @rpc
    def draft_keep(self, keys, choice):
        """*choice* ("keep", "drop", or None to take it back) for the rows *keys*."""
        d = self._fd_there()
        if d is None or self._fd_busy() or choice not in (KEEP, DROP, None):
            return False
        keep = dict(self.get("fd_keep") or {})
        for k in keys:
            if keep.get(k) == DROP and choice != DROP and not self._fd_back(d, k):
                continue
            if d.at(k):
                if choice is None:
                    keep.pop(k, None)
                else:
                    keep[k] = choice
        self.set(fd_keep=keep)
        self._fd_later(d)
        return True

    def _fd_back(self, d, key):
        """The dropped row *key* is wanted again: when its part of the movie's music went to another row, it gets its next
        one.  False when there is none left."""
        row = d.tunes.get(key)
        if not row or not row.get("film") or row["sure"] == "own" \
                or not any(row["start"] < b and row["end"] > a for a, b in self._fd_taken(d, key)):
            return True
        if not self._fd_turn(d, key):
            self._fd_show(note="Another piece of music has this part of the movie now, and no other part is free.")
            return False
        self._fd_again(d, key)
        return True

    @rpc
    def draft_another(self, key):
        """The next best proposal for a row, and round to the first again."""
        d = self._fd_there()
        row = d and d.at(key)
        if not row or self._fd_busy() or len(row["others"]) < 2:
            return False
        if key in d.tunes:
            if not self._fd_turn(d, key):
                self._fd_show(note="No other part of the movie's music is free for this one.")
                return False
            self.draft_keep([key], None)
            self._fd_again(d, key)
            return True
        row["n"] = (row["n"] + 1) % len(row["others"])
        other = row["others"][row["n"]]
        if key in d.lines:
            row.update(i=other[0], j=other[1], like=other[2])
            self._fd_line(d, row)
        else:
            long = row.get("long", row["end"] - row["start"])
            row.pop("box", None)
            row.update(start=other[0], end=round(other[0] + long, 3), like=other[1], sure=film_draft.sure(other[1]))
        self.draft_keep([key], None)            # what was decided was about the other one
        self._fd_again(d, key)
        return True

    @rpc
    def draft_song_set(self, key, song, start):
        """The user's own choice for a music row: the song, or the movie, and where the part starts."""
        d = self._fd_there()
        row = d and d.tunes.get(key)
        film = bool(row and d.music and song == d.film_path)
        if not row or self._fd_busy() or not film and song not in d.songs:
            return False
        if film:
            where = d.music["where"]
            if not row.get("film") and not start and where:     # the movie was picked: where its music begins
                start = where[0][0]
            start, end = film_music.part_from(where, d.music["seconds"], row["seconds"], start)
        else:
            total = video.probe_video_duration(song) or 0.0
            long = min(row["seconds"], total or row["seconds"])
            start = round(max(0.0, min(float(start), max(0.0, total - long))), 3)
            end = round(start + long, 3)
        row.update(song=song, start=start, end=end, sure="own", film=film)
        self.draft_keep([key], KEEP)
        self._fd_again(d, key)
        return True

    # ---- the lines of the movie, by their words
    @rpc
    def draft_line_find(self, text, voice=0):
        """``{"total", "hits"}``: every line of the movie with the words *text*, of one *voice* when it is given."""
        d = self._fd_there()
        if d is None or not d.heard:
            return {"total": 0, "hits": []}
        lines = d.heard["lines"]
        got = line_draft.find(lines, str(text or ""), int(voice or 0))
        return {"total": len(got), "hits": [{"key": SAID + str(i), "start": lines[i][0], "end": lines[i][1], "words": lines[i][2],
                                             "voice": lines[i][3]} for i in got[:FOUND]]}

    def _fd_said(self, d, key):
        """The number of the found line *key*, or None."""
        n = key[len(SAID):] if isinstance(key, str) and key.startswith(SAID) else ""
        return int(n) if d is not None and d.heard and n.isdigit() and int(n) < len(d.heard["lines"]) else None

    @rpc
    def draft_line_play(self, key):
        """Cut a line that was found, to be played: it is in ``fd_files`` in a moment."""
        d = self._fd_there()
        if self._fd_said(d, key) is None or self._fd_busy():
            return False
        with d.lock:
            d.first = [key] + [k for k in d.first if k != key]
        self._fd_want(d, [key])
        return True

    @rpc
    def draft_line_set(self, key, said):
        """The user's own choice for a callout: the line *said* that was found."""
        d = self._fd_there()
        row, n = d and d.lines.get(key), self._fd_said(d, said)
        if not row or n is None or self._fd_busy():
            return False
        row.update(i=n, j=n)
        self._fd_line(d, row)["sure"] = "own"
        self.draft_keep([key], KEEP)
        self._fd_again(d, key)
        return True

    # ---- "Change": the window of "Use part of a clip", on the movie
    @rpc
    def draft_change(self, key):
        d = self._fd_there()
        row = d and d.rows.get(key)
        if not row or self._fd_busy() or d.film is None:
            return False
        self.clipcut_close()
        self._cc = {"rel": key, "project": d.project, "slot": tuple(row["size"]), "stock": row["seconds"], "n": 0,
                    "source": d.film_path, "alpha": False, "saving": False, "film": d.film, "fmt": d.fmt}
        self.set(clip_cut={"rel": key, "slot": os.path.splitext(os.path.basename(key))[0], "stock": row["seconds"],
                           "sw": row["size"][0], "sh": row["size"][1], "fit": {"how": "hold", "seconds": row["seconds"]},
                           "busy": False, "error": "", "name": os.path.basename(d.film_path), "clip": None,
                           "saving": False, "pct": 0, "film": d.film.seconds})
        box = row.get("box")
        self._fd_scene(row["start"], row["end"], None if box in (None, film_draft.WHOLE) else box,
                       box == film_draft.WHOLE)
        return True

    @rpc
    def draft_scene(self, at, box=None, whole=False):
        """In "Change": another place of the movie, *at* seconds from its start."""
        cut = self._cc
        if not cut or "film" not in cut or (self.get("clip_cut") or {}).get("busy"):
            return False
        long = min(cut["stock"], cut["film"].seconds)
        at = max(0.0, min(float(at), cut["film"].seconds - long))
        self._fd_scene(at, at + long, box, bool(whole))
        return True

    def _fd_scene(self, start, end, box, whole):
        """Show the movie around *start* to *end* in "Change", with that part marked."""
        cut, film = self._cc, self._cc["film"]
        cut["n"] += 1
        n = cut["n"]
        self._cc_show(busy=True, error="", clip=None)
        first = max(0.0, start - SCENE_AROUND)
        last = min(film.seconds, end + SCENE_AROUND)

        def _run():
            out = {"error": "", "clip": None}
            try:
                path = film_draft.scene(film, first, last - first, cut["fmt"], lambda: self._cc is not cut)
                if path is None:
                    return
                got = clip_cut.read(path)
                total = got["seconds"]
                out["clip"] = {"id": n, "path": path, "ver": str(n), **got, "facts": vh.media_facts(path)[1],
                               "start": min(start - first, total), "end": min(end - first, total), "at": first,
                               "box": list(box or film.box_for(cut["slot"])), "whole": whole, "proxy": path,
                               "proxy_err": "", "proxy_busy": False}
            except Exception as exc:                            # noqa: BLE001
                out["error"] = str(exc) or exc.__class__.__name__
            self.ctx.loop.post(lambda: self._cc is cut and cut["n"] == n and self._cc_show(busy=False, **out))
        threading.Thread(target=_run, daemon=True, name="pad-draft-scene").start()

    def _fd_changed(self, cut, start, end, box):
        """"Use part of a clip" was used on the movie: the part is the row's proposal, and kept."""
        d, clip = self._fd_there(), (self.get("clip_cut") or {}).get("clip")
        row = d and d.rows.get(cut["rel"])
        if not row or not clip:
            return "That clip is not in the draft any more."
        row.setdefault("long", row["end"] - row["start"])
        row.update(start=round(clip["at"] + start, 3), end=round(clip["at"] + end, 3), sure="own",
                   box=film_draft.WHOLE if box is None else [float(v) for v in box])
        self.clipcut_close()
        self.draft_keep([cut["rel"]], KEEP)
        self._fd_again(d, cut["rel"])
        return True

    # --------------------------------------------------------------- using it
    @rpc
    def draft_use(self):
        """Cut the kept rows at full quality and make them the slots' replacements: True when it started, or why
        not."""
        d = self._fd_there()
        if d is None or self._fd_busy():
            return False
        if self._is_running():
            return "Wait for the build to finish first."
        keep = self.get("fd_keep") or {}
        rows = {k: dict(r) for k, r in d.rows.items() if keep.get(k) == KEEP and k in self._by_rel}
        tunes = {k: dict(r) for k, r in d.tunes.items() if keep.get(k) == KEEP}
        lines = {k: dict(r) for k, r in d.lines.items() if keep.get(k) == KEEP}
        if not rows and not tunes and not lines:
            return "Keep at least one proposal first."
        need = sum((r["end"] - r["start"]) * r["size"][0] * r["size"][1] for r in rows.values()) * 1.5 \
            + sum((r["seconds"] if r.get("film") else r["end"] - r["start"]) * 192000 for r in tunes.values()) \
            + sum((r["end"] - r["start"]) * 192000 for r in lines.values()) + (200 << 20)
        try:
            free = shutil.disk_usage(d.project).free
        except OSError:
            free = need
        if free < need:
            return "The project's drive needs about %.1f GB free for these, and has %.1f GB." % (need / 1e9, free / 1e9)
        # the small clips wait: the full ones have the processor
        d.halt()
        self._fd_show(step="use", pct=0, text="Cutting the clips…" if rows else "Making the music…" if tunes else "Cutting the lines…", error="", note="")
        threading.Thread(target=self._fd_cut, args=(d, d.run, d.stop, rows, tunes, lines), daemon=True,
                         name="pad-draft-use").start()
        return True

    def _fd_cut(self, d, run, stop, rows, tunes, lines):
        made, failed, songs, spoken, raw = {}, [], {}, {}, 0
        same = {}
        for k, r in rows.items():               # the same clip in two slots is cut once
            same.setdefault((r["start"], r["end"], str(r.get("box")), tuple(r["size"]), r["sound"]), []).append(k)
        reels = {k: r for k, r in tunes.items() if r.get("film")}
        tunes = {k: r for k, r in tunes.items() if k not in reels}
        reel_long = sum(r["end"] - r["start"] for r in reels.values()) / 5.0
        total = sum(k[1] - k[0] for k in same) + sum(r["end"] - r["start"] for r in tunes.values()) / 50.0 + reel_long
        talk = sum(r["end"] - r["start"] + 2 for r in lines.values()) / 5.0
        total = total + talk or 1.0
        done, lock, told = {}, threading.Lock(), [0.0]

        def tell(key, value, text):
            with lock:
                done[key] = value
                now = time.monotonic()
                if now - told[0] < 0.3:
                    return
                told[0] = now
                pct = round(100 * sum(done.values()) / total)
            self._fd_post(d, run, lambda: self._fd_show(pct=pct, text=text))

        def cut(item):
            key, slots = item
            if stop.is_set():
                return
            r = rows[slots[0]]
            box = r.get("box")
            long = r["end"] - r["start"]
            box = None if box == film_draft.WHOLE else box or d.film.box_for(r["size"])
            try:
                path = clip_cut.save(
                    d.film_path, r["start"], r["end"], box, tuple(r["size"]), d.project, False, stop.is_set,
                    lambda p: tell(key, p * long, "Cutting the clips: %d of %d" % (len(made), len(rows))),
                    crf=QUALITY, sound=r["sound"], sizes=(1, 2))
            except Exception as e:                              # noqa: BLE001 - told at the end
                failed.append((slots[0], str(e) or e.__class__.__name__))
                return
            if path:
                for s in slots:
                    made[s] = path
        why = ""
        with ThreadPoolExecutor(CUTTERS) as pool:
            list(pool.map(cut, same.items()))
        if tunes and not stop.is_set():
            try:
                songs = song_draft.make(tunes, d.project, stop.is_set, lambda p: tell(
                    SONG, p * sum(r["end"] - r["start"] for r in tunes.values()) / 50.0, "Cutting the songs…")) or {}
                self._fd_audio_list(d, stop)                    # after a restart nobody has opened that tab yet
            except film_draft.Cancelled:
                pass
            except Exception as e:                              # noqa: BLE001
                why = str(e) or e.__class__.__name__
        if reels and not stop.is_set():
            try:
                self._fd_reel_cut(d, stop, reels, songs, lambda v: tell("reels", v * reel_long, "Making the music…"))
                self._fd_audio_list(d, stop)
            except film_draft.Cancelled:
                pass
            except Exception as e:                              # noqa: BLE001 - what is made already is good
                why = str(e) or e.__class__.__name__
        if lines and not stop.is_set():
            try:
                got = line_draft.make(d.film_path, d.heard["track"], lines, d.project, stop.is_set, lambda p, t="": tell(
                    LINE, p * talk, t or "Cutting the lines…"), lambda *a: self.ctx.loop.post(self.log, *a))
                spoken, raw = got or ({}, 0)
                self._fd_audio_list(d, stop)
            except film_draft.Cancelled:
                pass
            except Exception as e:                              # noqa: BLE001
                why = str(e) or e.__class__.__name__

        def _done():
            if self._fd is d and d.run == run and not stop.is_set() and vh.same_dir(d.project, self._cc_project()):
                self._fd_used(d, made, songs, failed, why, spoken, raw)
                return
            self._fd_drop({**made, **songs, **spoken})              # stopped: nothing uses them
        self.ctx.loop.post(_done)

    def _fd_reel_cut(self, d, stop, rows, made, tell):
        """Put the movie's music for the kept *rows* in the project: ``{row: file}`` in *made*.  What was heard in the window
        is there already; the rest is made now, and gets another part of the movie as it would there."""
        todo = dict(rows)
        while todo:
            if stop.is_set():
                raise film_draft.Cancelled()
            some = self._fd_batch(todo, film_music.BATCH)
            got = film_music.make_batch(d.film_path, d.music["track"], some, d.music["split"], stop.is_set,
                                        progress=lambda v: tell((len(made) + v * len(some)) / len(rows)))

            def look(k, wrong):
                good = k not in d.tunes or self._fd_good(d, k, wrong)
                return good, dict(d.tunes[k]) if k in d.tunes else None
            for k, (path, wrong) in got.items():
                good, now = self.ctx.loop.call(look, k, wrong)
                todo.pop(k)
                if good:
                    made[k] = film_music.save(path, d.project, d.film_path)
                elif now:
                    todo[k] = now
            tell(len(made) / len(rows))

    @staticmethod
    def _fd_drop(made):
        for path in set(made.values()):
            try:
                os.remove(path)
            except OSError:
                pass

    def _fd_used(self, d, made, songs, failed, why, spoken, raw):
        made = {k: p for k, p in made.items() if k in self._by_rel and k not in self._m_virtual}
        if made:
            self._fd_assign(made)
        put, audio, sounds = {}, self._fd_audio(), {**songs, **spoken}
        reels = [(d.tunes[k]["start"], d.tunes[k]["end"]) for k in songs if k in d.tunes and d.tunes[k].get("film")]
        music = ("music", "piece of music is", "pieces of music are") if reels else ("songs", "song is", "songs are")
        what = " and ".join(w for w, there in ((music[0], songs), ("lines", spoken)) if there)
        if sounds and audio is not None:                        # all at once, so one press takes them all back
            d.earlier = audio.assign_many({k.partition(":")[2]: p for k, p in sounds.items()})
            if d.earlier is None:
                why = "The Audio tab is busy, so nothing was put in its slots. Try again in a moment."
                self._fd_drop(sounds)
            else:
                put = sounds
                if reels:
                    d.music["used"] += reels
                d.took = len(reels)
        for k in made:
            d.rows.pop(k, None)
        for k in put:
            (d.lines if k.startswith(LINE) else d.tunes).pop(k, None)
        keep = {k: v for k, v in (self.get("fd_keep") or {}).items() if d.at(k)}
        files = {k: v for k, v in (self.get("fd_files") or {}).items() if d.at(k)}
        self._fd_publish(d)
        self.set(fd_keep=keep, fd_files=files)
        for rel, e in failed:
            self.log("Draft from a movie: %s could not be cut: %s" % (rel, e), "error")
        said = []
        if made:
            said.append("%d %s now in %s. Undo on this tab takes them all back." % (
                len(made), "clip is" if len(made) == 1 else "clips are", "its slot" if len(made) == 1 else "their slots"))
        for some, one, many in ((songs, *music[1:]), (spoken, "line is", "lines are")):
            if put and some:
                said.append("%d %s now in %s on the Audio tab." % (
                    len(some), one if len(some) == 1 else many, "its slot" if len(some) == 1 else "their slots"))
        if put and raw:
            said.append("%s the movie's own sound under the voice, as PAD could not take it out." % (
                "All of the lines still have" if raw == len(spoken) else "%d of them still %s" % (raw, "has" if raw == 1 else "have")))
        if failed:
            why = "%d %s could not be cut: %s" % (len(failed), "clip" if len(failed) == 1 else "clips", failed[0][1])
        with d.lock:
            d.todo = [k for k in d.todo if d.at(k)]
            d.reels = [k for k in d.reels if d.at(k)]
        self._fd_show(step="review", pct=0, text="", note=" ".join(said), error=why, songs_back=what if put else "",
                      of=len(d.rows) + len(d.tunes), made=self._fd_made(files))
        dock_of(self).end("film", failed=bool(why))
        self._fd_keep_draft(d)
        self._fd_makers(d)
        if said:
            self.log("Draft from a movie: " + " ".join(said), "success")

    @undoable("the clip from the draft for %s", "%d clips from the draft")
    def _fd_assign(self, made):
        for rel, path in made.items():
            if self._asis_for(rel):
                self._asis[rel] = False         # a cut clip has to be converted like any other video
            self._assign[rel] = path
        self._save_staged()
        self._update_trim_enabled()
        self._refresh_list()
        if self._current in made:
            self._reload_rep_pane(self._current)
            self._update_note(self._current)

    @rpc
    def draft_songs_back(self):
        """Take the songs and lines of the last Use out of their slots, and put back what was there."""
        d = self._fd_there()
        audio = self._fd_audio()
        if d is None or not d.earlier or audio is None:
            return False
        if audio.assign_many(d.earlier) is None:
            return False
        d.earlier = {}
        if d.took and d.music:                  # those parts of the movie are free again
            del d.music["used"][-d.took:]
        d.took = 0
        what = (self.get("film_draft") or {}).get("songs_back") or "songs"
        self._fd_show(songs_back="", note="The %s %s out of %s again." % (
            what, "is" if what == "music" else "are", "its slots" if what == "music" else "their slots"))
        return True
