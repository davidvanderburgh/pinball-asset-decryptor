"""PAD-2468: the Replace Video tab's "Draft from a movie" window.

The user picks a movie, songs, or both.  A worker reads them (``core/film_draft.py``, ``core/song_draft.py``) and the
window lists a proposal for every slot, each to keep, change or drop.  Nothing is anybody's replacement until "Use":
then the kept ones are cut at full quality and become the slots' picks, the clips as one Undo step.

Keys of the ``video`` namespace:

- ``film_draft``: the window: ``open``, ``step`` ("pick", "work", "review", "use"), what was picked, how far it is
- ``fd_rows``, ``fd_songs``: the proposals; ``fd_left``: the slots without one, and why
- ``fd_keep``: ``{row: "keep" / "drop"}``; a row is a clip's slot, or "song:" and a sound's
- ``fd_files``: ``{row: small clip or song to play}``, "" when it could not be made
- ``fd_strip``: PAD-2562, the movie as a strip of film, or None.  ``tiles``: frames along it, None until made.
  ``scenes``: the pieces it is cut into, one for each of the first rows; they fly to their rows once and are gone
  (``draft_landed``).  ``pics``: ``{row: its scene's picture}``, shown until the row has its small clip

The draft goes on when the window is closed, and what was decided is kept in the project folder.
"""

import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..core import clip_cut, film_draft, picture_search, song_draft, video
from ..core.audio import detect_audio_info
from ..core.video_slots import pristine_slot
from . import compat, video_helpers as vh
from .tabs.base import rpc
from .video_undo import undoable

SONG = "song:"
PREVIEWERS = 4                  # small clips made at once
CUTTERS = 3                     # full ones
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
        self.rows, self.tunes = {}, {}          # row -> proposal
        self.stop = threading.Event()           # set: the draft is gone, or its Cancel was pressed
        self.run = 0                            # a new number for every start, so an old one's news is dropped
        self.lock = threading.RLock()
        self.todo, self.first = [], []          # rows without a small clip; the ones on screen
        self.makers = 0
        self.news, self.told = {}, 0.0
        self.earlier = {}                       # the sounds' picks before the last Use

    def halt(self):
        """Whatever is running for the draft stops, and its news is not heard any more."""
        with self.lock:
            self.stop.set()
            self.stop = threading.Event()
            self.run += 1
            self.makers = 0


class FilmDraftMixin:
    _fd = None

    # ------------------------------------------------------------ what is shown
    def _fd_show(self, **values):
        self.set(film_draft={**(self.get("film_draft") or {}), **values})

    def _fd_blank(self):
        why = picture_search.problem()
        return {"open": True, "step": "pick", "film": None, "songs": [], "redo": False, "pct": 0, "text": "",
                "error": "", "note": "", "can_songs": self._fd_audio() is not None, "no_film": why,
                "download": 0 if why else picture_search.download_size(), "made": 0, "of": 0, "songs_back": False}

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
        self.set(film_draft=None, fd_rows=[], fd_songs=[], fd_left=[], fd_keep={}, fd_files={}, fd_strip=None)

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
        self.set(film_draft=self._fd_blank(), fd_rows=[], fd_songs=[], fd_left=[], fd_keep={}, fd_files={}, fd_strip=None)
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
    def draft_start(self, redo=False):
        """Make the draft: True when it started, or why not."""
        d = self._fd_there()
        if d is None:
            return False
        if not d.film_path and not d.songs:
            return "Choose a movie or some songs first."
        d.halt()
        slots, left = self._fd_slots(redo) if d.film_path else ([], [])
        if d.film_path and not slots and not d.songs:
            return "Every clip has a replacement already. Tick the box to draft those too."
        self._fd_show(step="work", pct=0, text="Getting ready…", error="", note="", redo=bool(redo))
        self.set(fd_rows=[], fd_songs=[], fd_left=[], fd_keep={}, fd_files={}, fd_strip=None)
        with d.lock:
            d.todo, d.news, d.rows, d.tunes = [], {}, {}, {}
        threading.Thread(target=self._fd_work, args=(d, d.run, d.stop, slots, left, bool(redo)), daemon=True,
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

    def _fd_work(self, d, run, stop, slots, left, redo):
        """The worker behind Start."""
        said = [0.0, ""]
        both = bool(d.film_path and d.songs)

        def tell(part, text):
            now = time.monotonic()
            if now - said[0] >= 0.3 or text != said[1]:
                said[:] = [now, text]
                self._fd_post(d, run, lambda: self._fd_show(pct=round(100 * part), text=text))
        try:
            film, clips, got, strip = None, [], {}, None
            if d.film_path:
                film, clips, got, strip = self._fd_clips(
                    d, run, stop, slots, left, lambda v, t: tell(v * (0.9 if both else 1.0), t))
            tunes, songs = [], {}
            if d.songs:
                tunes, songs = self._fd_tunes(d, stop, redo, left, lambda v, t: tell(0.9 + v * 0.1 if both else v, t))
            film_draft.trim_cache()
            self._fd_post(d, run, self._fd_ready, d, film, clips, got, tunes, songs, left, strip)
        except (film_draft.Cancelled, picture_search.Cancelled):
            pass
        except Exception as e:                                  # noqa: BLE001
            why = str(e) or e.__class__.__name__
            if not isinstance(e, (film_draft.DraftError, picture_search.SearchError)):
                self.ctx.loop.post(self.log, "Draft from a movie failed: %r" % e, "error")
                why = "The draft could not be made: " + why

            def failed():
                self._fd_show(step="pick", pct=0, text="", error=why, open=True)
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
            0.92 * (0.8 * a + 0.2 * b), "Reading the movie and the game's clips…"), opened)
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

    def _fd_tunes(self, d, stop, redo, left, tell):
        """``(slots, proposals)`` of the game's music."""
        tell(0.0, "Waiting for the Audio tab's list…")
        slots = self._fd_music(d, stop, redo, left)
        heard, n = [], [0]
        every = [(p, p) for p in d.songs] + [(path, rel) for rel, path in slots]

        def hear(item):
            if stop.is_set():
                return None
            got = song_draft.listen(item[0], item[1], stop.is_set)
            n[0] += 1
            tell(0.9 * n[0] / len(every), "Listening to the songs…")
            return got
        with ThreadPoolExecutor(4) as pool:
            heard = list(pool.map(hear, every))
        if stop.is_set():
            raise film_draft.Cancelled()
        songs, tunes = [s for s in heard[:len(d.songs)] if s], [s for s in heard[len(d.songs):] if s]
        if not songs:
            raise film_draft.DraftError("None of the songs could be read.")
        silent = {rel for rel, _path in slots} - {s.name for s in tunes}
        left += [[SONG + rel, "blank"] for rel in sorted(silent)]
        return tunes, song_draft.propose(tunes, songs, stop.is_set, lambda v: tell(0.9 + 0.1 * v, "Matching the songs…"))

    def _fd_music(self, d, stop, redo, left):
        """``[(slot, stock file)]`` of the music, once the Audio tab has read this project."""
        audio, listed = self._fd_audio_list(d, stop)

        def music():
            key, out = audio._cat_key_fn(), []
            for s in audio._slots:
                rel = s.rel_path
                if key(s) != "music" or rel in audio._foreign or (audio._uses and audio._uses.get(rel) == []):
                    continue
                if not redo and (audio._assign.get(rel) or rel in audio._missing or audio._changed_on_disk(rel)):
                    left.append([SONG + rel, "replaced"])
                else:
                    out.append((rel, audio._stock_path(rel) or s.abs_path))
            return out
        # the tab reads the lengths after it lists the sounds, and a long one counts as music
        with ThreadPoolExecutor(8) as pool:
            infos = list(pool.map(lambda s: s.info or (None if stop.is_set() else detect_audio_info(s.abs_path)), listed))
        for s, info in zip(listed, infos):
            s.info = s.info or info
        return self.ctx.loop.call(music)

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

    def _fd_ready(self, d, film, clips, got, tunes, songs, left, strip=None):
        d.film = film
        if film is not None:
            self._fd_show(film={"name": os.path.basename(film.path), "path": film.path, "seconds": film.seconds})
        by = {c.rel: c for c in clips}
        d.rows = {rel: {**got[rel], "n": 0, "stock": by[rel].path, "seconds": by[rel].seconds, "size": list(by[rel].size),
                        "sound": by[rel].sound} for rel in self._by_rel if rel in got}
        for row in d.rows.values():
            row["others"] = [[row["start"], row["like"]]] + row["others"]
        audio = self._fd_audio()
        at = {t.name: t for t in tunes}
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
        self.log("Draft from a movie: %d of %d clips%s have a proposal." % (
            n, n + sum(1 for r in left if not r[0].startswith(SONG) and r[1] != "replaced"),
            " and %d of the music's sounds" % len(d.tunes) if d.tunes else ""), "success")

    def _fd_restore(self, d, kept):
        """The draft this project keeps, as far as its slots and files are still there."""
        try:
            path = kept.get("film") or ""
            if path and os.path.isfile(path):
                d.film_path, d.film = path, film_draft.Film.from_head(path, kept["head"])
                d.rows = {rel: row for rel, row in kept["rows"].items()
                          if rel in self._by_rel and os.path.isfile(row["stock"])}
            d.songs = [p for p in kept.get("picked") or [] if os.path.isfile(p)]
            d.tunes = {k: row for k, row in kept["songs"].items()
                       if os.path.isfile(row["song"]) and os.path.isfile(row["stock"])}
            if not d.rows and not d.tunes:
                if path and not os.path.isfile(path) and kept["rows"]:
                    self._fd_show(error="This project has a draft from %s, but the movie is not where it was. Put it "
                                        "back, or choose a movie to start another draft." % os.path.basename(path))
                return
            keep = {k: v for k, v in (kept.get("keep") or {}).items() if k in d.rows or k in d.tunes}
            self._fd_show(film={"name": os.path.basename(path), "path": path, "seconds": d.film.seconds}
                          if d.film else None,
                          songs=[{"name": os.path.basename(p), "path": p} for p in d.songs])
            self.set(fd_left=[r for r in kept.get("left") or []])
            self._fd_review(d, keep)
        except (KeyError, TypeError, ValueError, AttributeError):       # damaged: the pick step is there already
            d.film_path, d.songs, d.film, d.rows, d.tunes = "", [], None, {}, {}
            self.set(film_draft=self._fd_blank(), fd_left=[])

    def _fd_keep_draft(self, d):
        """Keep the draft and what was decided in the project folder."""
        try:
            film_draft.save_draft(d.project, {
                "film": d.film_path if d.film else "", "head": d.film.head() if d.film else None, "picked": d.songs,
                "rows": d.rows, "songs": d.tunes, "keep": self.get("fd_keep") or {}, "left": self.get("fd_left") or []}
                if d.rows or d.tunes else None)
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
            out.update(song=row["song"], song_name=os.path.splitext(os.path.basename(row["song"]))[0])
        else:
            out.update(w=row["size"][0], h=row["size"][1], sound=row["sound"])
        return out

    def _fd_publish(self, d, which="both"):
        if which != "songs":
            self.set(fd_rows=[self._fd_row(k, r) for k, r in d.rows.items()])
        if which != "rows":
            self.set(fd_songs=[self._fd_row(k, r) for k, r in d.tunes.items()])

    def _fd_review(self, d, keep):
        self._fd_publish(d)
        self.set(fd_keep=keep, fd_files={})
        with d.lock:
            d.todo = list(d.rows) + list(d.tunes)
            d.news = {}
        self._fd_show(step="review", pct=0, text="", error="", made=0, of=len(d.todo))
        self._fd_makers(d)

    # ------------------------------------------------------- the small clips
    def _fd_makers(self, d):
        """Enough threads to make the small clips that are left."""
        with d.lock:
            want = min(PREVIEWERS, len(d.todo)) - d.makers
            d.makers += max(0, want)
        for _ in range(want):
            threading.Thread(target=self._fd_make, args=(d, d.run, d.stop), daemon=True, name="pad-draft-clip").start()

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
                row = d.tunes.get(key) if key.startswith(SONG) else d.rows.get(key)
                if row is None:
                    continue
                at = (row["start"], row["end"], row.get("song"), row.get("box"))
                try:
                    if key.startswith(SONG):
                        path = song_draft.preview(row["song"], row["start"], row["end"], stop.is_set)
                    else:
                        path = film_draft.preview(d.film, row["start"], row["end"] - row["start"], tuple(row["size"]),
                                                  d.fmt, stop.is_set, row.get("box"))
                except Exception:                               # noqa: BLE001 - shown on its row
                    path = ""
                if path is None:                                # stopped half way: it is still to do
                    with d.lock:
                        d.todo.insert(0, key)
                    return
                now = d.tunes.get(key) if key.startswith(SONG) else d.rows.get(key)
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
        self._fd_show(made=len(files))

    def _fd_again(self, d, key):
        """The row *key* is another proposal now: its small clip is made first."""
        files = dict(self.get("fd_files") or {})
        files.pop(key, None)
        with d.lock:
            d.news.pop(key, None)
            if key in d.todo:
                d.todo.remove(key)
            d.todo.insert(0, key)
            d.first = [key] + [k for k in d.first if k != key]
        self.set(fd_files=files)
        strip = self.get("fd_strip")
        if strip and key in strip["pics"]:                      # the picture of the other proposal
            self.set(fd_strip={**strip, "pics": {k: v for k, v in strip["pics"].items() if k != key}})
        self._fd_publish(d, "songs" if key.startswith(SONG) else "rows")
        self._fd_makers(d)
        self._fd_later(d)

    @rpc
    def draft_seen(self, keys):
        """The rows on screen: theirs are made first."""
        d = self._fd_there()
        if d is not None and isinstance(keys, list):
            with d.lock:
                d.first = [k for k in keys if isinstance(k, str)][:200]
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
        row = d and (d.rows.get(key) or d.tunes.get(key))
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
            if k in d.rows or k in d.tunes:
                if choice is None:
                    keep.pop(k, None)
                else:
                    keep[k] = choice
        self.set(fd_keep=keep)
        self._fd_later(d)
        return True

    @rpc
    def draft_another(self, key):
        """The next best proposal for a row, and round to the first again."""
        d = self._fd_there()
        row = d and (d.rows.get(key) or d.tunes.get(key))
        if not row or self._fd_busy() or len(row["others"]) < 2:
            return False
        row["n"] = (row["n"] + 1) % len(row["others"])
        other = row["others"][row["n"]]
        if key in d.tunes:
            row.update(song=other[0], start=other[1], end=other[2], like=other[3], sure=song_draft.sure(-other[3]))
        else:
            long = row.get("long", row["end"] - row["start"])
            row.pop("box", None)
            row.update(start=other[0], end=round(other[0] + long, 3), like=other[1], sure=film_draft.sure(other[1]))
        self.draft_keep([key], None)            # what was decided was about the other one
        self._fd_again(d, key)
        return True

    @rpc
    def draft_song_set(self, key, song, start):
        """The user's own choice for a music row: the song and where the part starts."""
        d = self._fd_there()
        row = d and d.tunes.get(key)
        if not row or self._fd_busy() or song not in d.songs:
            return False
        total = video.probe_video_duration(song) or 0.0
        long = min(row["seconds"], total or row["seconds"])
        start = max(0.0, min(float(start), max(0.0, total - long)))
        row.update(song=song, start=round(start, 3), end=round(start + long, 3), sure="own")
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
        if not rows and not tunes:
            return "Keep at least one proposal first."
        need = sum((r["end"] - r["start"]) * r["size"][0] * r["size"][1] for r in rows.values()) * 1.5 \
            + sum((r["end"] - r["start"]) * 192000 for r in tunes.values()) + (200 << 20)
        try:
            free = shutil.disk_usage(d.project).free
        except OSError:
            free = need
        if free < need:
            return "The project's drive needs about %.1f GB free for these, and has %.1f GB." % (need / 1e9, free / 1e9)
        # the small clips wait: the full ones have the processor
        d.halt()
        self._fd_show(step="use", pct=0, text="Cutting the clips…" if rows else "Cutting the songs…", error="", note="")
        threading.Thread(target=self._fd_cut, args=(d, d.run, d.stop, rows, tunes), daemon=True,
                         name="pad-draft-use").start()
        return True

    def _fd_cut(self, d, run, stop, rows, tunes):
        made, failed, songs = {}, [], {}
        same = {}
        for k, r in rows.items():               # the same clip in two slots is cut once
            same.setdefault((r["start"], r["end"], str(r.get("box")), tuple(r["size"]), r["sound"]), []).append(k)
        total = sum(k[1] - k[0] for k in same) + sum(r["end"] - r["start"] for r in tunes.values()) / 50.0 or 1.0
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

        def _done():
            if self._fd is d and d.run == run and not stop.is_set() and vh.same_dir(d.project, self._cc_project()):
                self._fd_used(d, made, songs, failed, why)
                return
            for path in set(made.values()) | set(songs.values()):       # stopped: nothing uses them
                try:
                    os.remove(path)
                except OSError:
                    pass
        self.ctx.loop.post(_done)

    def _fd_used(self, d, made, songs, failed, why):
        made = {k: p for k, p in made.items() if k in self._by_rel and k not in self._m_virtual}
        if made:
            self._fd_assign(made)
        put, audio = {}, self._fd_audio()
        if songs and audio is not None:
            d.earlier = audio.assign_many({k[len(SONG):]: p for k, p in songs.items()})
            if d.earlier is None:
                why = "The Audio tab is busy, so the songs were not used. Try again in a moment."
            else:
                put = songs
        for k in made:
            d.rows.pop(k, None)
        for k in put:
            d.tunes.pop(k, None)
        keep = {k: v for k, v in (self.get("fd_keep") or {}).items() if k in d.rows or k in d.tunes}
        files = {k: v for k, v in (self.get("fd_files") or {}).items() if k in d.rows or k in d.tunes}
        self._fd_publish(d)
        self.set(fd_keep=keep, fd_files=files)
        for rel, e in failed:
            self.log("Draft from a movie: %s could not be cut: %s" % (rel, e), "error")
        said = []
        if made:
            said.append("%d %s now in %s. Undo on this tab takes them all back." % (
                len(made), "clip is" if len(made) == 1 else "clips are", "its slot" if len(made) == 1 else "their slots"))
        if put:
            said.append("%d %s now in %s on the Audio tab." % (
                len(put), "song is" if len(put) == 1 else "songs are", "its slot" if len(put) == 1 else "their slots"))
        if failed:
            why = "%d %s could not be cut: %s" % (len(failed), "clip" if len(failed) == 1 else "clips", failed[0][1])
        with d.lock:
            d.todo = [k for k in d.todo if k in d.rows or k in d.tunes]
        self._fd_show(step="review", pct=0, text="", note=" ".join(said), error=why, songs_back=bool(put),
                      of=len(d.rows) + len(d.tunes), made=len(files))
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
        """Take the songs of the last Use out of their slots, and put back what was there."""
        d = self._fd_there()
        audio = self._fd_audio()
        if d is None or not d.earlier or audio is None:
            return False
        if audio.assign_many(d.earlier) is None:
            return False
        d.earlier = {}
        self._fd_show(songs_back=False, note="The songs are out of their slots again.")
        return True
