# -*- coding: utf-8 -*-
"""padplaylog.py - what a Python game plays, for the app's Sound and video log (PAD-2754).

Put in by the launchers that run a game's own Python (American Pinball, Spooky's and Dutch Pinball's P-ROC titles), only
when PAD_PLAYLOG_FILE is set.  Each sound, song and clip the game starts is one JSON line there; what a line holds:
pinball_decryptor/core/play_log.py.

  hook_mixer(module)   the game's sound module, whichever mixer it uses.  SDL2_mixer by ctypes (American Pinball) and
                       pygame.mixer (Spooky, Dutch Pinball) both load a sound from a path once and play the loaded one
                       later, so the path is kept at the load and written at the play: the file named is the one that
                       was played, also when a sound has several recordings.
  hook_movies(module)  procgame's MovieLayer: a clip starts when its first frame is asked for

The newer American Pinball titles play in another program (apiav), which tools/ap_emu/padplaylog.c listens to.

Nothing here may stop a game: every hook swallows its own errors.  Python 2.7 to 3.14.
"""
import json
import os
import sys
import time

PATH = os.environ.get("PAD_PLAYLOG_FILE") or ""
CAP = 8 << 20
_fd = [None, 0]


def note(kind, f=None, loop=0, **more):
    """One line: *kind* is sound, music or video."""
    if not PATH:
        return
    try:
        if _fd[0] is None:
            _fd[0] = os.open(PATH, os.O_WRONLY | os.O_APPEND)
        ev = dict((k, v) for k, v in more.items() if v is not None)
        ev.update(s=round(time.time(), 3), k=kind)
        if f:
            ev["f"] = text(f)
        if loop:
            ev["loop"] = 1
        raw = (json.dumps(ev) + "\n").encode("utf-8")
        _fd[1] += len(raw)
        if _fd[1] < CAP:
            os.write(_fd[0], raw)
    except Exception:
        pass


def text(v):
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else v


def full(path):
    """The path as the game opened it, whole: its folder says which of two files of one name it is."""
    p = text(path)
    try:
        return os.path.realpath(p)
    except Exception:
        return p


# ------------------------------------------------------------------ SDL2_mixer through ctypes
_chunks, _songs, _deep = {}, {}, [0]


def _addr(ptr):
    import ctypes
    return ctypes.cast(ptr, ctypes.c_void_p).value


def _loader(real, into):
    def load(*a, **k):
        r = real(*a, **k)
        try:
            if r:
                into[_addr(r)] = full(a[0] if a else k.get("file"))
        except Exception:
            pass
        return r
    return load


def _player(real, kind, n_loops):
    def play(*a, **k):
        _deep[0] += 1                                       # Mix_PlayChannel is Mix_PlayChannelTimed inside: one play
        try:
            r = real(*a, **k)
        finally:
            _deep[0] -= 1
        try:
            if not _deep[0] and r is not None and r >= 0:   # -1: the mixer refused it, so nothing was heard
                if kind == "sound":
                    path = _chunks.get(_addr(a[1] if len(a) > 1 else k.get("chunk")))
                else:
                    path = _songs.get(_addr(a[0] if a else k.get("music")))
                n = a[n_loops] if len(a) > n_loops else k.get("loops", 0)
                note(kind, path, n not in ((0,) if kind == "sound" else (0, 1)), ch=int(r) if kind == "sound" else None)
        except Exception:
            pass
        return r
    return play


#: function -> (kind, which argument says how often)
SDL_PLAYS = {"Mix_PlayChannel": ("sound", 2), "Mix_PlayChannelTimed": ("sound", 2), "Mix_FadeInChannel": ("sound", 2),
             "Mix_FadeInChannelTimed": ("sound", 2), "Mix_PlayMusic": ("music", 1), "Mix_FadeInMusic": ("music", 1),
             "Mix_FadeInMusicPos": ("music", 1)}


def hook_sdl(*modules):
    """The mixer's functions wherever the game has them: in sdl2.sdlmixer, and as names of its sound module."""
    from sdl2 import sdlmixer
    made = {}
    for name in list(SDL_PLAYS) + ["Mix_LoadWAV", "Mix_LoadMUS"]:
        real = getattr(sdlmixer, name, None)
        if real is None:
            continue
        if name in SDL_PLAYS:
            made[name] = (real, _player(real, *SDL_PLAYS[name]))
        else:
            made[name] = (real, _loader(real, _chunks if name == "Mix_LoadWAV" else _songs))
    for m in (sdlmixer,) + modules:
        for name, (real, ours) in made.items():
            if getattr(m, name, None) is real:
                setattr(m, name, ours)
    return bool(made)


# ------------------------------------------------------------------ pygame.mixer
def hook_pygame():
    """pygame.mixer's own types can't be given methods, so the module's names are: Sound is a class of ours over the
    real one, Channel and find_channel answer with the real channel in a thin wrapper."""
    from pygame import mixer
    if getattr(mixer, "_pad_playlog", False):
        return True
    Real, channel, find = mixer.Sound, mixer.Channel, mixer.find_channel

    class Sound(Real):
        def __init__(self, *a, **k):
            Real.__init__(self, *a, **k)
            what = a[0] if a else k.get("file")
            self._pad_path = full(what) if isinstance(what, (str, type(u""))) else None

        def play(self, *a, **k):
            r = Real.play(self, *a, **k)
            if r is not None:
                _heard(self, a[0] if a else k.get("loops", 0), None)
                return Channel(r, None)
            return r

    class Channel(object):
        __slots__ = ("_real", "_n")

        def __init__(self, real, n):
            object.__setattr__(self, "_real", real)
            object.__setattr__(self, "_n", n)

        def __getattr__(self, name):
            return getattr(self._real, name)

        def __eq__(self, other):
            return self._real == getattr(other, "_real", other)

        def __ne__(self, other):
            return not self == other

        def __hash__(self):
            return hash(self._real)

        def play(self, sound, *a, **k):
            r = self._real.play(sound, *a, **k)
            _heard(sound, a[0] if a else k.get("loops", 0), self._n)
            return r

        def queue(self, sound):
            path, same = getattr(sound, "_pad_path", None), False
            try:                                            # a song kept going by queueing it again is one play
                same = path and path in [getattr(s, "_pad_path", None)
                                         for s in (self._real.get_sound(), self._real.get_queue())]
            except Exception:
                pass
            r = self._real.queue(sound)
            if not same:
                _heard(sound, 0, self._n)                   # listed when it is asked for
            return r

    def _heard(sound, loops, n):
        path = getattr(sound, "_pad_path", None)
        song = "/music/" in (path or "").replace("\\", "/")
        note("music" if song else "sound", path, loops not in (0, None), ch=n)

    def a_channel(n):
        return Channel(channel(n), n)

    def a_free(*a, **k):
        r = find(*a, **k)
        return None if r is None else Channel(r, None)
    mixer.Sound, mixer.Channel, mixer.find_channel = Sound, a_channel, a_free
    music, now = mixer.music, [None]
    load, play = music.load, music.play

    def m_load(*a, **k):
        r = load(*a, **k)
        what = a[0] if a else k.get("filename")
        now[0] = full(what) if isinstance(what, (str, type(u""))) else None
        return r

    def m_play(*a, **k):
        r = play(*a, **k)
        note("music", now[0], (a[0] if a else k.get("loops", 0)) not in (0, 1))
        return r
    music.load, music.play = m_load, m_play
    mixer._pad_playlog = True
    return True


# ------------------------------------------------------------------ procgame's clips
def hook_movies(layers, movie):
    """*layers* and *movie*: procgame.dmd's modules of those names."""
    M, L = movie.Movie, getattr(layers, "MovieLayer", None)
    if L is None or getattr(L, "_pad_playlog", False):
        return
    opens = "load" if hasattr(M, "load") else "__init__"       # the older procgame opens the file as it makes the Movie
    load, step, back, make = getattr(M, opens), L.next_frame, L.reset, L.__init__

    def m_load(self, *a, **k):
        r = load(self, *a, **k)
        f = a[0] if a else k.get("filename")
        if f:
            self._pad_path = full(f)
        return r

    def l_init(self, *a, **k):
        r = make(self, *a, **k)
        f = k.get("movie_file_path")
        if f:
            self._pad_path = full(f)
        return r

    def path(layer):
        """The layer's own file, or its movie's: the ffmpeg kind keeps the name itself."""
        m = getattr(layer, "movie", None)
        f = getattr(layer, "_pad_path", None) or getattr(m, "_pad_path", None) or getattr(m, "filename", None)
        return full(f) if f else None

    def next_frame(self, *a, **k):
        first = getattr(self, "frame_pointer", None) == 0 and not getattr(self, "_pad_first", False)
        r = step(self, *a, **k)
        try:
            now, was = time.time(), getattr(self, "_pad_when", 0)
            self._pad_first, self._pad_when = getattr(self, "frame_pointer", None) == 0, now
            if first and not (getattr(self, "repeat", False) and now - was < 0.5):     # going round again is one play
                note("video", path(self), bool(getattr(self, "repeat", False)))
        except Exception:
            pass
        return r

    def reset(self, *a, **k):
        self._pad_first, self._pad_when = False, 0
        return back(self, *a, **k)
    setattr(M, opens, m_load)
    L.__init__, L.next_frame, L.reset, L._pad_playlog = l_init, next_frame, reset, True


def hook_alice(cls):
    """Alice Cooper: a Unity program beside the game draws the screen, and the game's tcpclient tells it each clip by
    a name of config/asset_list.json."""
    files = {}
    try:
        with open("config/asset_list.json") as f:
            files = dict((e["key"], "assets/dmd/" + e["file"]) for e in json.load(f) if e.get("key") and e.get("file"))
    except Exception:
        pass

    def told(real, clip, loop):
        def ask(self, *a, **k):
            r = real(self, *a, **k)
            try:
                names = dict(zip(real.__code__.co_varnames[1:], a), **k)
                if names.get(clip) and not (real.__name__ == "quick_video" and getattr(self, "BLOCK_QUICK_VIDEOS", 0) is True):
                    note("video", files.get(names[clip], str(names[clip])), str(names.get(loop, "")).lower() in ("true", "1"))
            except Exception:
                pass
            return r
        return ask
    if not getattr(cls, "_pad_playlog", False):
        cls._pad_playlog = True
        for name in ("quick_video", "append_video"):
            real = getattr(cls, name, None)
            if real is not None:
                setattr(cls, name, told(getattr(real, "__func__", real), "animation", "loop"))


def hook_dp(log):
    """The Big Lebowski: every sound and song is a pygame Sound, every clip a Sequence's .cdmd."""
    if not PATH:
        return
    done = []
    try:
        if hook_pygame():
            import dp.sound_controller
            sc = dp.sound_controller.SoundController
            reg = sc.register_sound

            def register_sound(self, key, sound_path, *a, **k):
                """The game makes the Sound from the file's bytes: its path is only known here."""
                r = reg(self, key, sound_path, *a, **k)
                try:
                    for s in self.sounds.get(key) or ():
                        if getattr(s, "_pad_path", "") is None:
                            s._pad_path = full(sound_path)
                except Exception:
                    pass
                return r
            sc.register_sound = register_sound
            done.append("sounds")
    except Exception as e:
        log("play log: no sounds: %r" % (e,))
    try:
        import dp.sequence
        cls = dp.sequence.Sequence
        step = cls.next_frame

        def next_frame(self, *a, **k):
            try:
                if int(round(self.frame_pointer)) == 0 and len(getattr(self.animation, "frames", None) or ()) > 1:
                    now, was = time.time(), getattr(self, "_pad_when", 0)
                    if now - was > 0.5 and not getattr(self, "_pad_first", False):
                        note("video", full(self.path + self.anim_name), False)
                    self._pad_first = True
                else:
                    self._pad_first = False
                self._pad_when = time.time()
            except Exception:
                pass
            return step(self, *a, **k)
        cls.next_frame = next_frame
        done.append("clips")
    except Exception as e:
        log("play log: no clips: %r" % (e,))
    log("play log: %s" % (", ".join(done) or "nothing to listen to"))


def hook_procgame(log):
    """Everything above that this game has."""
    import importlib
    if not PATH:
        return
    done = []

    def there(name):
        try:
            return importlib.import_module(name)
        except ImportError:
            return None

    def part(name, what):
        try:
            what()
            done.append(name)
        except Exception as e:
            log("play log: no %s: %r" % (name, e))
    sound = there("procgame.sound")
    layers, movie = there("procgame.dmd.layers"), there("procgame.dmd.movie")
    if getattr(sound, "mixer", None) is not None:
        part("pygame sounds", hook_pygame)
    elif sound is not None:
        part("SDL sounds", lambda: hook_sdl(sound))
    if layers is not None and movie is not None:
        part("clips", lambda: hook_movies(layers, movie))
    log("play log: %s" % (", ".join(done) or "nothing to listen to"))
