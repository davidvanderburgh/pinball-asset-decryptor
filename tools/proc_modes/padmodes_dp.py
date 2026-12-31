"""padmodes_dp.py - PAD's custom modes in Dutch Pinball's The Big Lebowski (PAD-2155).

The Big Lebowski is a frozen Python 2.7 program on Dutch Pinball's own `dp` framework: procgame's design under other
names (dp.main.Main, dp.mode.Mode, a mode queue, switch handlers that answer SWITCH_STOP). So the shared mode runtime,
padmodes_proc.py (Spooky's and American Pinball's), runs here too: its PadRuntime is made over dp.mode.Mode, and the
game is handed to it through DpGame, which gives it the few names procgame has and dp has not (score() with a
number, sound).

HOW IT GETS INTO THE GAME. tools/padvm/padvm_py.so (LD_PRELOAD) runs padvm_proc.py from $PADVM_DIR in each of the
game's two processes; padvm_proc.py calls install() here when this file is beside it. On the machine that folder is
the Multi-boot update's pad/vm (tools/dp_emu/mkdpmulti.py --modes), on the rig $DP_RIG/vm (run_game.sh PADMODES_DIR):

    pad/padvm_py.so
    pad/vm/padvm_proc.py  padmodes_dp.py  padmodes_proc.py  padvideo_proc.py  padblocks_proc.py  padcode_proc.py  padmix_proc.py  padhold_proc.py  padown_proc.py  padlights_proc.py  padchat_proc.py  padcaptions.py  padapiav.py
    pad/vm/modes/title.cfg  pad/vm/modes/*.mode  (and the modes' own sound and picture files)

  THE RULES' PROCESS (MainProcess): at the game's first tick (dp.main.Main.tick) the mode files are read and
  PadRuntime goes into the game's mode queue. The game's reset (at boot and after every game) empties the queue, so it
  goes back in after each. The game's events reach it from the game's own calls: start_game (evt_game_starting),
  ball_starting (evt_ball_starting), ball_ended (evt_ball_ending), game_ended (evt_game_ending) and the tilt mode's
  tilt() (evt_tilt).
  Points go through the game's own Main.score(ScoringEntry): the player's score goes up by the entry's points, no
  rounding, no playfield multiplier (an entry of ours has none); the Dude Abides total counts them too, as the game's
  own do. While the game plays its bowling mode, Main.score() scores nothing but the bowling challenge, ours neither.
  Sounds: the game's sound keys, played by its SoundController (dp's Mode.sound), muted when the game is.
  The panel: a dp layer of ours (the game's own fonts, TextLayers in a GroupedLayer) as PadRuntime's layer: the
  game's DisplayController draws it over its modes', on the colour DMD, as it draws every mode's.
  The settings page, the practice menu, co-op's result, colour-blind inserts, spoken scores and competition are the
  shared runtime's own (PAD-2357): this file gives them the game's ball save, voice volume, high score entry and
  drawing. A folder with only a title.cfg that asks for one of them runs too.
  Music modes and sounds, random clips and attract items (PAD-2358) are the shared runtime's files and picks too; the
  section "sounds, clips, attract" below puts them into dp's SoundController, Sequence and layers.
  THE SCREEN'S PROCESS: nothing; it only shows what the rules' process drew.

Log: PAD_MODES_LOG, else padmodes.log beside this file. PADMODES_PORT=<file>: the port report (switches, lamps, coils,
sounds, fonts, the game's modes, the display, the measured points scale). Never into the game: every step is guarded.
"""
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
#: above the game's modes (its own go up to a few thousand), below a video mode of padvm's (100000)
PRIORITY = 90000
#: the game draws its display this many times a second, a clip's frame each time (its files say no speed)
CLIP_FPS = 30.0
_state = {"pid": None, "pm": None, "rt": None, "failed": False, "proto": None, "main": None, "feed": None}


def _pm():
    """padmodes_proc.py beside this file (it finds padvideo_proc, padblocks_proc, padcode_proc, padmix_proc, padhold_proc and padapiav beside itself)."""
    if _state["pm"] is None:
        m = sys.modules.get("padmodes_proc")
        if m is None:
            import imp
            m = imp.load_source("padmodes_proc", os.path.join(_HERE, "padmodes_proc.py"))
        _state["pm"] = m
    return _state["pm"]


def log(msg):
    _pm().log(msg)


def install():
    """Once per process (padvm_proc.py runs again in the screen's forked process)."""
    if _state["pid"] == os.getpid():
        return
    _state["pid"] = os.getpid()
    import multiprocessing
    if multiprocessing.current_process().name != "MainProcess":
        return                  # the screen's process shows what the rules' process drew
    if not os.path.isdir(os.path.join(_HERE, "modes")) and not os.environ.get("PADMODES_PORT"):
        return
    for what, hook in (("sounds", hook_sounds), ("captions", hook_captions), ("random clips", hook_clips),
                       ("themes", hook_themes)):      # before the game loads its own
        try:
            hook()
        except Exception:
            log("%s: off, the game's own play: %s" % (what, traceback.format_exc()))
    import dp.main
    cls = dp.main.Main
    orig = cls.tick

    def tick(self, *a, **k):
        if _state["feed"] is not None:
            _state["feed"].step(self)
        r = orig(self, *a, **k)
        _trace_tick()
        if THEME["due"]:
            theme_tick()
        if _state["rt"] is None and not _state["failed"]:
            try:
                _join(self)
            except Exception:
                _state["failed"] = True
                log("the modes failed, the game runs stock: %s" % traceback.format_exc())
        elif _state["rt"] and not _state.get("loaded"):
            try:    # the game loads its assets (Preloader) before attract: say once when that is over
                if not any(type(m).__name__ == "Preloader" for m in self.modes):
                    _state["loaded"] = True
                    log("the game has loaded (no Preloader in its mode queue)")
            except Exception:
                _state["loaded"] = True
        return r
    cls.tick = tick
    log("loaded: PadModes runtime (dp) from %s, pid %d: the modes join at the game's first tick" % (_HERE, os.getpid()))


# ================================================================================================ the game, as procgame
class DpSound(object):
    """game.sound as padmodes_proc.py plays it: the game's SoundController (sounds: key -> [pygame Sound])."""

    @staticmethod
    def _sc():
        import dp
        return dp.SoundController.instance

    @property
    def sounds(self):
        return getattr(self._sc(), "sounds", None) or {}

    def play(self, key):
        import dp
        if getattr(dp.Main.instance, "mute", False):
            log("sound %s: the game is muted (Main.mute), not played" % key)
            return None
        ch = self._sc().play(key)
        log("sound %s: SoundController.play -> %s" % (key, "a channel" if ch is not None else "None"))
        return ch

    def register_sound(self, key, path, is_voice=False):
        self._sc().register_sound(key, path, False)

    # PAD-2492: a mode's own music.  The game's songs are Sounds too ("music_..."), started and queued by its rules, so
    # they go on without a sound while ours plays and are as loud as before after it.
    music = {}          # key -> the file
    hushed = []         # (the game's Sound, its volume)
    hushers = []        # who wants them quiet: a mode's music, a video mode
    bed = None

    def hush(self, who, on):
        if on:
            if who not in self.hushers:
                self.hushers.append(who)
            if not self.hushed:
                for key, sounds in list(self.sounds.items()):
                    if key.startswith("music_"):
                        for s in sounds:
                            self.hushed.append((s, s.get_volume()))
                            s.set_volume(0.0)
            return
        if who in self.hushers:
            self.hushers.remove(who)
        if not self.hushers:
            for s, was in self.hushed:
                s.set_volume(was)
            del self.hushed[:]

    def register_music(self, key, path):
        self.music[key] = path

    def loop(self, path):
        """The file over and over at the game's music volume, until the sound it gives is stopped (None: muted)."""
        import dp
        sc = self._sc()
        if sc is None or getattr(dp.Main.instance, "mute", False):
            return None
        s = _our_sound(path)
        ch = s.play(loops=-1)
        if ch is not None:
            sc.set_channel_volume(ch, getattr(sc, "get_music_volume", sc.get_sfx_volume)())
        return s

    def play_music(self, key, loops=-1):
        if self.bed is not None:
            self.bed.stop()
        self.hush("music", True)
        self.bed = self.loop(self.music[key])

    def stop_music(self):
        if self.bed is not None:
            self.bed.stop()
            self.bed = None
        self.hush("music", False)


class DpGame(object):
    """dp.main.Main as procgame's GameController: every name of the game's, and score(points), sound, game_tilted."""

    def __init__(self, main):
        object.__setattr__(self, "main", main)
        object.__setattr__(self, "sound", DpSound())
        object.__setattr__(self, "ball_save", DpBallSave())
        object.__setattr__(self, "trough", DpTrough())

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "main"), name)

    def __setattr__(self, name, value):
        setattr(self.main, name, value)

    @property
    def display_width(self):
        return _display_size(self.main)[0]

    @property
    def display_height(self):
        return _display_size(self.main)[1]

    def current_player(self):
        return self.main.current_player()

    @property
    def ball(self):
        """The ball in play, 0 in attract (the settings page opens only then)."""
        b = getattr(self.main, "ball", None)
        if b is None:
            p = self.main.current_player()
            b = getattr(p, "ball", None) if p is not None else 0
            if b is None:
                b = 1 if p is not None else 0
        return b

    @property
    def game_tilted(self):
        t = _tilt_mode()
        return bool(getattr(t, "tilted", False)) if t is not None else False

    def enable_ball_saver(self, num_balls_to_save=1, time=0, now=True, allow_multiple_saves=False):
        """The game's own ball save, for *time* seconds: it saves every ball that drains in them."""
        self.ball_save._bs().enable(time)

    def score(self, points):
        """The game's own score call: Main.score(ScoringEntry)."""
        e = _entry(int(points))
        if e is None:
            p = self.main.current_player()
            if p is not None:
                p.score += int(points)
            return None
        return self.main.score(e)


def _entry(points):
    """A ScoringEntry of ours: the category and type of one of the game's own (game.scoring.Scoring)."""
    S = sys.modules.get("game.scoring")
    if S is None:
        return None
    if _state["proto"] is None:
        for k in sorted(dir(S.Scoring)):
            v = getattr(S.Scoring, k, None)
            if isinstance(v, S.ScoringEntry):
                _state["proto"] = v
                break
    p = _state["proto"]
    if p is None:
        return None
    return S.ScoringEntry("PAD custom mode", points, getattr(p, "category", None), getattr(p, "type", None))


def _voice_volume():
    """The game's own voice volume (0-1, the operator's setting) for the spoken scores; 0 while the game is muted."""
    import dp
    if getattr(dp.Main.instance, "mute", False):
        return 0.0
    return dp.SoundController.instance.get_voice_volume()


def _entering_initials():
    """The game's high score entry is up."""
    m = sys.modules.get("game.modes.highscore.highscore_manager") or sys.modules.get("game.modes.highscore")
    inst = getattr(getattr(m, "HighscoreManager", None), "instance", None)
    return bool(getattr(inst, "is_active", False))


class DpTrough(object):
    """PAD-2367: game.trough as padmodes_proc.py asks it.  The game's Trough keeps the number of balls it wants in
    play (its own multiball raises it) and launches until that many are out."""

    @staticmethod
    def _t():
        return sys.modules["game.modes.mech.trough"].Trough.instance

    @property
    def num_balls_in_play(self):
        n = self._t().num_balls_in_play
        return int(n() if callable(n) else n)

    def add_balls(self, n):
        t = self._t()
        t.desired_balls_in_play = max(1, int(t.desired_balls_in_play or 0)) + int(n)
        return "%d wanted" % t.desired_balls_in_play


class DpBallSave(object):
    """game.ball_save as padmodes_proc.py asks it: the game's BallSave mode."""

    @staticmethod
    def _bs():
        return sys.modules["game.modes.ballsave"].BallSave.instance

    def is_active(self):
        return bool(self._bs().is_active)

    def time_remaining(self):
        return self._bs().time_left()

    def disable(self):
        self._bs().disable()

    def set_time(self, secs):
        """PAD-2743: *secs* seconds from now, shorter or longer: its own enable() only ever makes it longer."""
        if self.time_remaining() > secs:
            self._bs().disable()
        self._bs().enable(secs)


def _tilt_mode():
    t = sys.modules.get("game.modes.tilt")
    return getattr(getattr(t, "Tilt", None), "instance", None) if t is not None else None


# ================================================================================================ sounds, clips, attract
# PAD-2358: the Audio tab's music modes and sound options, the Video tab's random clips and the Attract tab's items.
# The files, the picks, the operator's rows and when an item goes up are the shared runtime's (padmodes_proc.py);
# this is how dp keeps and plays them.  SoundController.sounds is key -> [pygame Sound, ...]: play() shuffles the
# list and plays its first, and the game stops, fades, queues and asks for a sound through that same first entry.  So
# a key's list is changed in place, to the one sound picked, before each play, and everything after finds that sound.
SOUNDS = {}         # key -> [(the game's Sound, its path), ...] in the order registered, for a key with sounds of ours
OURS = {}           # id(Sound) -> Sound: the ones of ours
OUR_FILES = {}      # our file -> its Sound


def _our_sound(full):
    if full not in OUR_FILES:
        import pygame
        s = pygame.mixer.Sound(full)
        OUR_FILES[full] = s
        OURS[id(s)] = s
    return OUR_FILES[full]


def _files_for(path):
    """Every file of ours that may play in place of the game's sound at *path*."""
    pm = _pm()
    c, out = pm.SND["cfg"], []
    out += [f for (_m, k), f in c["set"].items() if pm.sound_matches(k, path)]
    for d in (c["turn"], c["mturn"]):
        for k, files in d.items():
            if pm.sound_matches(k[1] if isinstance(k, tuple) else k, path):
                out += files
    for pool, keys in c["jpool"].items():
        if any(pm.sound_matches(k, path) for k in keys):
            out += [f for p, _w, f in c["jsong"] if p == pool]
    return [f for f in out if f]


def pick_sound(sc, key):
    """The game is about to play *key*: its list becomes the one sound to play now."""
    ent = SOUNDS.get(key)
    if not ent:
        return
    pm = _pm()
    cur = sc.sounds[key][0]
    new, path = ent[pm._snd_rand().randrange(len(ent))] if len(ent) > 1 else ent[0]
    full, what = pm.sound_choice(path)
    if full:
        try:
            new = _our_sound(full)
            log("sounds: %s -> %s (music mode %d, %s)" % (key, os.path.basename(full), pm.SND["mode"], what))
        except Exception as e:
            log("sounds: %s would not load (%s); the game's own %s plays" % (os.path.basename(full), e, key))
    if new is cur:
        sc.sounds[key] = [new]
        return
    if key.startswith("music_") and cur.get_num_channels():
        cur.stop()                          # the game stops a song by its key, and that names the new one from here on
    sc.set_duck_music_sound(new, cur in sc.sounds_duck_music)
    sc.sounds[key] = [new]


def play_file(full, why):
    """A shot's or a flipper button's sound, at the game's own effects volume."""
    import dp
    pm = _pm()
    sc = dp.SoundController.instance
    if sc is None or getattr(dp.Main.instance, "mute", False):
        return
    ch = _our_sound(full).play()
    if ch is not None:
        sc.set_channel_volume(ch, sc.get_sfx_volume())
    log("sounds: %s -> %s (music mode %d)" % (why, os.path.basename(full), pm.SND["mode"]))


def hook_captions():
    """PAD-2489: each registration of a sound that has words is noted, and a play of one of them is watched until one of
    its recordings is heard (padcaptions.py)."""
    pm = _pm()
    if not pm.CC.C.load(pm._cc_title(pm.MODE_DIR), pm.MODE_DIR):
        return
    import dp.sound_controller
    cls = dp.sound_controller.SoundController
    reg, play = cls.register_sound, cls.play

    def register_sound(self, key, sound_path, *a, **k):
        had = list(self.sounds.get(key) or ())
        r = reg(self, key, sound_path, *a, **k)
        try:
            entry = pm.CC.C.find(os.path.abspath(sound_path))
            for s in (self.sounds.get(key) or ()) if entry else ():
                if not any(s is x for x in had):
                    pm.CC_TAKES.setdefault(key, []).append((lambda s=s: s.get_num_channels() > 0, entry))
        except Exception:
            log("captions: %s: %s" % (key, traceback.format_exc()))
        return r

    def play_(self, key, *a, **k):
        r = play(self, key, *a, **k)
        try:
            pm.CC.C.played(pm.CC_TAKES.get(key))
        except Exception:
            log("captions: %s: %s" % (key, traceback.format_exc()))
        return r
    cls.register_sound, cls.play = register_sound, play_


class DpWords(object):
    """PAD-2489: the words of a callout on the display, in the game's own letters. Its fonts come in one or two colours,
    so the letters are copied from the font's picture and given the color picked."""
    #: Small to Extra Large: the font, and how tall its capitals are to be (None: as they are)
    FONTS = (("8px_cambriabold_gold", None), ("10px_cambriabold_white", None), ("21px_clarendon_gold", 14),
             ("21px_clarendon_gold", 19))
    GAP = 3

    def __init__(self, mode):
        self.mode, self.size, self.cut = mode, _display_size(_state["main"]), {}
        self.glyphs(1)                          # a font it cannot read fails here, once

    def glyphs(self, size):
        """({letter: how opaque each of its dots is, as an 8-bit grey picture}, the height of a line's letters)."""
        if size not in self.cut:
            import dp
            import pygame
            import struct
            name, tall = self.FONTS[size]
            top, low = _font_ink(name)
            with open(dp.Main.asset_file("assets/fonts/%s/%s.cdmd" % (name, name), True), "rb") as f:
                _frames, w, h = struct.unpack("<3I", f.read(16)[4:16])
                px = bytearray(f.read(w * h * 4))
            cell, out = w // 10, {}
            low = min(cell, low + max(2, (low - top) // 4))             # the tails of g, p and y
            k = 1.0 if tall is None else float(tall) / max(1, _font_ink(name)[1] - top)
            for n in range(32, 127):
                x0, y0 = (n - 32) % 10 * cell, (n - 32) // 10 * cell
                if y0 + cell > h:
                    break
                rows = [px[((y0 + y) * w + x0) * 4:][:cell * 4] for y in range(top, low)]
                # opacity first, then the color: a letter's own dark edge is not part of it
                dots = [[r[x * 4] * max(r[x * 4 + 1:x * 4 + 4]) // 255 for x in range(cell)] for r in rows]
                used = [x for x in range(cell) if any(r[x] > 40 for r in dots)]
                if n == 32 or not used:
                    used = [0, max(1, cell // 5)]
                a, b = used[0], used[-1] + 1
                s = pygame.Surface((b - a, len(dots)), pygame.SRCALPHA, 32)
                for y, r in enumerate(dots):
                    for x in range(a, b):
                        if r[x]:
                            s.set_at((x - a, y), (255, 255, 255, r[x]))
                if k != 1.0:
                    s = pygame.transform.smoothscale(s, (max(1, int(round((b - a) * k))), max(1, int(round(len(dots) * k)))))
                out[chr(n)] = s
            self.cut[size] = out, out["A"].get_height()
        return self.cut[size]

    def plain(self, text):
        for a, b in ((u"\u2019", "'"), (u"\u2018", "'"), (u"\u201c", '"'), (u"\u201d", '"'), (u"\u2026", "..."),
                     (u"\u2013", "-"), (u"\u2014", "-")):
            text = text.replace(a, b)
        import unicodedata
        return "".join(c for c in unicodedata.normalize("NFKD", text) if 32 <= ord(c) < 127)

    def wide(self, text, size):
        g = self.glyphs(size)[0]
        return sum(g[c].get_width() + 1 for c in self.plain(text) if c in g)

    def fits(self, look):
        return lambda t: self.wide(t, look["size"]) <= self.size[0] * 0.94

    def show(self, lines, look, said=None):
        import dp
        import pygame
        CC, (W, H) = _pm().CC, self.size
        g, tall = self.glyphs(look["size"])
        wide = [self.wide(t, look["size"]) for t in lines]
        w, h = min(W, max(wide) + 8), min(H, (tall + 1) * len(lines) + self.GAP)
        x0, y0 = (W - w) // 2, 2 if look["place"] else H - h - 2
        out = pygame.Surface((W, H), pygame.SRCALPHA, 32)
        if CC.ALPHA[look["back"]]:
            out.fill((0, 0, 0, CC.ALPHA[look["back"]]), [x0, y0, w, h])
        for i, t in enumerate(lines if said is None else said):     # each where its whole line goes: no word moves
            x, y = (W - wide[i]) // 2, y0 + self.GAP // 2 + 1 + (tall + 1) * i
            row = pygame.Surface((max(1, wide[i]), tall), pygame.SRCALPHA, 32)
            at = 0
            for c in self.plain(t):
                if c in g:
                    row.blit(g[c], (at, 0))
                    at += g[c].get_width() + 1
            if not look["back"]:                # no box: the letters get an edge
                edge = row.copy()
                edge.fill((0, 0, 0, 255), None, pygame.BLEND_RGBA_MULT)
                for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (-1, 0), (1, 0), (0, -1), (0, 1)):
                    out.blit(edge, (x + dx, y + dy))
            row.fill(CC.RGB[look["color"]] + (255,), None, pygame.BLEND_RGBA_MULT)
            out.blit(row, (x, y))
        self.mode.layer = dp.FrameLayer(False, out)

    def off(self):
        self.mode.layer = None


def hook_sounds():
    """Before the game loads its sounds (its Preloader): each registration of a sound that has files of ours is noted
    and ours are loaded beside it, so nothing loads in play."""
    pm = _pm()
    if pm.SND["hooked"]:
        return
    pm.SND["hooked"] = True
    pm.SND["cfg"] = pm.load_sounds(pm.MODE_DIR)
    if pm.SND["cfg"] is None:
        return
    pm.SND["play_file"] = play_file
    import dp.sound_controller
    import dp.music_queue
    cls, queue = dp.sound_controller.SoundController, dp.music_queue.MusicQueue
    reg, play, vol, progress = cls.register_sound, cls.play, cls.set_channel_volume, queue.progress_queue

    def register_sound(self, key, sound_path, *a, **k):
        if key in SOUNDS:
            self.sounds[key] = [s for s, _p in SOUNDS[key]]     # the game's own list again, to add to
        had = len(self.sounds.get(key) or ())
        r = reg(self, key, sound_path, *a, **k)
        try:
            path = os.path.abspath(sound_path)
            got = self.sounds.get(key) or []
            if len(got) > had:
                if key in SOUNDS:
                    SOUNDS[key].append((got[-1], path))
                elif pm._snd_wanted(path):
                    SOUNDS[key] = [(s, path if s is got[-1] else "") for s in got]
                if pm._snd_wanted(path):
                    for full in _files_for(path):
                        _our_sound(full)
        except Exception:
            log("sounds: %s: %s" % (key, traceback.format_exc()))
        return r

    def play_(self, key, *a, **k):
        try:
            pick_sound(self, key)
        except Exception:
            log("sounds: %s plays the game's own: %s" % (key, traceback.format_exc()))
        return play(self, key, *a, **k)

    def set_channel_volume(self, channel, volume, *a, **k):
        if channel is not None and id(channel.get_sound()) in OURS:
            volume = min(1.0, volume * pm.snd_gain())
        return vol(self, channel, volume, *a, **k)

    def progress_queue(self):
        """A queue hands its next song to the mixer without play(): picked here."""
        try:
            cur, i = self.get_current_item(), self.queue_index + 1
            if self.channel and not (cur and cur.loops != 0) and i < len(self.queue):
                nxt = self.queue[i].music
                if cur is None or nxt is not cur.music:
                    pick_sound(dp.SoundController.instance, "music_" + nxt.name)
        except Exception:
            log("sounds: the music queue plays the game's own: %s" % traceback.format_exc())
        return progress(self)
    cls.register_sound, cls.play, cls.set_channel_volume = register_sound, play_, set_channel_volume
    queue.progress_queue = progress_queue


def _same_length(anim, n):
    """*anim* with *n* frames: cut, or its last frame held (the game drops a clip's empty last frames as it loads it,
    and everything timed on the clip counts the frames that are left)."""
    have = len(anim.frames)
    if have < n:
        anim.frames += [None] * (n - have)
        anim.frame_addresses += [anim.frame_addresses[-1]] * (n - have)
    else:
        del anim.frames[n:]
        del anim.frame_addresses[n:]
    return anim


def hook_clips():
    """Random clips: a Sequence's extras load with it, and its first frame picks which one this play shows.  They all
    have the game's own size and number of frames, so what the game times on the clip stays right."""
    pm = _pm()
    if pm.CLIPS["hooked"]:
        return
    pm.CLIPS["hooked"] = True
    pm.CLIPS["slots"] = pm.load_clips(pm.MODE_DIR)
    if not pm.CLIPS["slots"]:
        return
    import dp
    import dp.sequence
    cls = dp.sequence.Sequence
    load, nxt = cls.load_animation, cls.next_frame

    def load_animation(self):
        r = load(self)
        try:
            hit = pm._clip_slot(self.path + self.anim_name) if self.has_anim and self.animation else None
            if hit and getattr(self, "pad_clips", None) is None:
                own, anims = self.animation, [self.animation]
                for full in hit[1]:
                    a = dp.Animation().load(full)
                    if (a.width, a.height) != (own.width, own.height) or not a.frames:
                        log("random clips: %s is %sx%s, not the game's %sx%s; left out" % (
                            os.path.basename(full), a.width, a.height, own.width, own.height))
                        continue
                    a.mirror_x, a.mirror_y = own.mirror_x, own.mirror_y
                    anims.append(_same_length(a, len(own.frames)))
                self.pad_clips = (anims, pm.ClipBag(hit[0][1:], len(anims))) if len(anims) > 1 else ()
        except Exception:
            self.pad_clips = ()
            log("random clips: %s stays the game's own: %s" % (self.name, traceback.format_exc()))
        return r

    def next_frame(self, *a, **k):
        clips = getattr(self, "pad_clips", None)
        if clips and int(round(self.frame_pointer)) == 0:
            try:        # PAD-2497: a theme's clip goes before the random ones; it shows in place of the game's own
                mine = pm.th_clip_on(self.path + self.anim_name)
                self._animation = clips[0][0 if mine else clips[1].pick()]
            except Exception:
                log("random clips: %s" % traceback.format_exc())
                self.pad_clips = ()
        return nxt(self, *a, **k)
    cls.load_animation, cls.next_frame = load_animation, next_frame


# PAD-2497: themes.  Every picture and clip of this game is a .cdmd file, and each frame of it comes through
# Animation.get_frame.  So a theme changes them there: the frame is read from the theme's file instead, by its place in
# the game's own (the game reverses and repeats frames by their addresses).  The frames the game keeps in memory are
# read again when the theme changes, a few each pass.
THEME = {"files": {}, "own": {}, "new": {}, "held": {}, "due": [], "get": None}
THEME_BUDGET = 0.01             # seconds of a pass


def _theme_file(pm, name):
    """The file that the theme on now shows for the game's file *name*, or None."""
    files = THEME["files"].get(name)
    if files is None:
        files = THEME["files"][name] = pm._th_of("pics", name) or pm._th_of("clips", name) or {}
    return files.get(pm.TH["at"])


def _theme_frame(anim, index, new):
    """Frame *index* of the game's *anim* from the theme's file *new*, or None: the game's own shows."""
    own, th = THEME["own"].get(anim.filename), THEME["new"].get(new)
    if th is None:
        try:
            th = type(anim)()
            th.keep_trailing_empty_frames = True
            th.load(new)
            if not th.frames or (th.width, th.height) != (anim.width, anim.height):
                log("themes: %s is %sx%s, not the game's %sx%s; left out" % (
                    os.path.basename(new), th.width, th.height, anim.width, anim.height))
                th = False
        except Exception:
            log("themes: %s can't be read; the game's own shows: %s" % (new, traceback.format_exc()))
            th = False
        THEME["new"][new] = th
    if not th:
        return None
    if own is None:
        first = type(anim)().load(anim.filename)
        own = THEME["own"][anim.filename] = dict((a, i) for i, a in enumerate(first.frame_addresses))
    at = own.get(anim.frame_addresses[index])
    return None if at is None else THEME["get"](th, min(at, len(th.frames) - 1), False)


def hook_themes():
    pm = _pm()
    if not pm.load_themes(pm.MODE_DIR):
        return
    import weakref
    import dp
    cls = dp.Animation
    get = cls.get_frame
    keep = (get.__defaults__ or (False,))[0]
    THEME["get"], held = get, THEME["held"]

    def get_frame(self, index, store=keep, _file=None):
        new = _theme_file(pm, self.filename) if self.filename else None
        got = None
        if new and self.frames[index] is None:
            got = _theme_frame(self, index, new)
            if got is not None and store:
                self.frames[index] = got
        if got is None:
            got = get(self, index, store, _file)
        if store and THEME["files"].get(self.filename) and id(self) not in held:
            held[id(self)] = weakref.ref(self, lambda _r, i=id(self): held.pop(i, None))
        return got
    cls.get_frame = get_frame

    def change(_t):
        THEME["due"] = [(r, i) for r in list(held.values()) if r() is not None
                        for i, f in enumerate(r().frames) if f is not None][::-1]
    pm.th_apply = change


def theme_tick():
    """The kept frames still to change, for THEME_BUDGET of this pass."""
    end = time.time() + THEME_BUDGET
    while THEME["due"] and time.time() < end:
        ref, i = THEME["due"].pop()
        anim = ref()
        if anim is None or i >= len(anim.frames):
            continue
        was, anim.frames[i] = anim.frames[i], None
        try:
            anim.get_frame(i, True)
        except Exception:
            anim.frames[i] = was
            log("themes: %s stays as it is: %s" % (anim.filename, traceback.format_exc()))
    if not THEME["due"]:
        log("themes: the kept pictures are changed")


def _text_fonts(want):
    """The fonts a text card may take, the biggest first: the one title.cfg names, the panel's title font, then the
    plain white ones."""
    names = _fonts()
    white = sorted((n for n in names if n.endswith("cambriabold_white")), key=_font_height, reverse=True)
    out = [n for n in [want, TITLE_FONT] + white + [TEXT_FONT] if n in names]
    return out or names[:1]


def _load_picture(path):
    """A picture file as a true-colour surface (smoothscale takes nothing less)."""
    import pygame
    pic = pygame.image.load(path)
    if pic.get_bitsize() < 24:
        pic = pic.convert_alpha() if pygame.display.get_surface() else pic.convert(32)
    return pic


# PAD-2492: the parts of procgame.dmd that padmodes_proc.py draws a mode's pictures and clips with, over dp's layers.
# dp scales a layer itself (scale_x, scale_y) and its frames are pygame surfaces.
class DpFrame(object):
    """A picture, with procgame's names; scaled once, before it is shown."""

    def __init__(self, picture):
        import pygame
        self.width, self.height = picture.get_size()
        # the game asks a full-screen picture for its alpha channel, and dies on one without
        self.surface, self.layer = pygame.Surface((self.width, self.height), pygame.SRCALPHA, 32), None
        self.surface.blit(picture, (0, 0))

    def scale(self, _new, w, h):
        import pygame
        self.surface = pygame.transform.smoothscale(self.surface, (int(w), int(h)))
        self.width, self.height = int(w), int(h)
        if self.layer is not None:
            self.layer.frame = self.surface


class DpAnimation(object):
    """procgame's Animation, for the one thing asked of it: a picture file as its first frame."""

    def load(self, path):
        self.frames = [DpFrame(_load_picture(path))]
        return self


class DpDmd(object):
    Animation = DpAnimation

    @staticmethod
    def FrameLayer(opaque=False, frame=None):
        import dp
        frame.layer = dp.FrameLayer(opaque, frame.surface)
        return frame.layer

    @staticmethod
    def GroupedLayer(w, h, layers=None, opaque=False):
        import dp
        g = dp.GroupedLayer(w, h, list(layers or ()))
        g.opaque = opaque
        return g

    @staticmethod
    def MovieLayer(opaque=False, hold=True, repeat=False, movie_file_path=""):
        import dp
        anim = dp.Animation().load(movie_file_path)
        v = dp.AnimatedLayer(anim)
        v.hold, v.repeat = hold and not repeat, repeat
        v.reset_last_frame()            # the constructor leaves it at 0: one frame, then black for good
        v.get_width, v.get_height = (lambda: anim.width), (lambda: anim.height)
        return v

    @staticmethod
    def fit_layer(v, w, h):
        a = v.animation
        v.scale_x, v.scale_y = float(w) / a.width, float(h) / a.height
        return v

    @staticmethod
    def movie_secs(path):
        import dp
        return len(dp.Animation().load(path).frames) / CLIP_FPS


def make_attract(g, at):
    """The Attract tab's items over dp's Mode, drawn as dp layers."""
    pm = _pm()

    class DpAttract(pm._attract_class(_base())):
        def make_layer(self, it):
            import dp
            import pygame
            w, h = _display_size(_state["main"])
            # the game asks a full-screen picture for its alpha channel, and dies on one without
            black = pygame.Surface((w, h), pygame.SRCALPHA, 32)
            black.fill((0, 0, 0, 255))
            layers = [dp.FrameLayer(True, black)]
            path = os.path.join(self.at["dir"], it["file"])
            if it["kind"] == 2:
                lines, name = it["lines"], None
                for name in _text_fonts(self.at["font"]):
                    f, tops = _font(self, name), _line_tops([name] * len(lines), h)
                    inks = _font_ink(name)
                    if tops[0] + inks[0] >= 0 and tops[-1] + inks[1] <= h and all(
                            f.size(str(t))[0] <= w for t in lines if t):
                        break
                for text, y in zip(lines, _line_tops([name] * len(lines), h)):
                    if text:
                        t = dp.TextLayer(w // 2, y, _font(self, name), justify="center")
                        t.set_text(str(text))
                        layers.append(t)
            elif it["kind"] == 1:
                anim = dp.Animation().load(path)
                top = dp.AnimatedLayer(anim)
                top.hold = True
                top.reset_last_frame()          # the constructor leaves it at 0: one frame, then black for good
                top.set_target_position((w - anim.width) // 2, (h - anim.height) // 2)
                self.clip = top
                layers.append(top)
            else:
                pic = _load_picture(path)
                pw, ph = pic.get_size()
                k = min(float(w) / pw, float(h) / ph)
                size = max(1, int(round(pw * k))), max(1, int(round(ph * k)))
                black.blit(pygame.transform.smoothscale(pic, size), ((w - size[0]) // 2, (h - size[1]) // 2))
            layer = dp.GroupedLayer(w, h, layers)
            layer.opaque = True
            return layer

        def clip_over(self):
            v = self.clip
            return v is not None and v.frame_pointer >= len(v.animation.frames) - 1
    return DpAttract(g, at)


# ================================================================================================ the runtime
def _attract_mode():
    m = sys.modules.get("game.modes.attract")
    return getattr(getattr(m, "Attract", None), "instance", None)


def _attract_runs():
    """PAD-2466: the game's attract mode is up."""
    return bool(getattr(_attract_mode(), "is_active", False))


def _high_scores():
    """PAD-2466: the best scores the game's attract shows, from its database: the initials, or the name of a player
    who has none."""
    return [(r["initials"] or r["firstname"], r["score"]) for r in _attract_mode().get_high_scores(None)]


class DpPhoto(object):
    """PAD-2466: a champion's photo over the whole screen, at the screen's own size (a mode's ``fullres_layer``)."""

    def __init__(self, mode):
        import dp
        self.mode = mode
        self.size = tuple(int(x) for x in dp.Display.instance.get_scaled_size())
        self.pic = None

    def up(self, data):
        import io
        import pygame
        pic = pygame.image.load(io.BytesIO(data), "photo.jpg")
        self.pic = pygame.Surface(pic.get_size(), 0, 32)        # with no alpha of its own: pygame fades only such a one
        self.pic.blit(pic, (0, 0))

    def show(self, part):
        import dp
        import pygame
        w, h = self.size
        out = pygame.Surface((w, h), pygame.SRCALPHA, 32)       # the game dies on a screen with no alpha channel
        out.fill((0, 0, 0, 255))
        self.pic.set_alpha(int(255 * part))
        out.blit(self.pic, ((w - self.pic.get_width()) // 2, (h - self.pic.get_height()) // 2))
        if getattr(self.mode, "fullres_layer", None) is None:
            self.mode.fullres_layer = dp.FrameLayer(False, out)
        else:
            self.mode.fullres_layer.frame = out

    def off(self):
        self.mode.fullres_layer = self.pic = None


def _base():
    import dp.mode

    class DpMode(dp.mode.Mode):
        """AdvancedMode's constructor over dp's Mode (priority, not an in-game mode, kept on tilt)."""
        Game = "Game"

        def __init__(self, game=None, priority=PRIORITY, mode_type=None):
            self.game = game
            dp.mode.Mode.__init__(self, priority, False, False)
    return DpMode


def make_runtime(game, modes, title, port=""):
    pm = _pm()

    class DpRuntime(pm._runtime_class(_base())):
        PLAY = pm.PV.DpPlay             # PAD-2492: a video mode, on the game's full-resolution layer

        def __init__(self, *a, **k):
            self.dp_panel = self.dp_group = self.fullres_layer = None
            super(DpRuntime, self).__init__(*a, **k)

        def mode_started(self):
            log("PadRuntime is in the game's mode queue (priority %d)" % self.priority)
            self.pad_keys_join()

        def mode_stopped(self, status=None):
            self.pad_stop_all("the game's modes were cleared (%s)" % (status,))
            self.pad_vote("game_end")               # PAD-2580

        def pad_show_play(self, play):
            self.layer = play.layer if play is not None else None
            self.fullres_layer = play.fullres if play is not None else None

        def pad_dmd(self):
            return DpDmd

        def pad_music_loop(self, path):
            """The file over and over at the game's music volume, until the sound it gives is stopped (None: muted)."""
            return self.game.sound.loop(path)

        def pad_draw(self, timer_only=False):
            if self.pad_video is not None:
                self.pad_show_play(self.pad_video)
                return
            try:
                self.layer = dp_names(self) or self.dp_layer()
                self.pad_over_draw()                    # PAD-2369
            except Exception:
                log("panel failed: %s" % traceback.format_exc())
                self.layer = None

        def pad_boxes(self, boxes):
            return dp_over(self, boxes)

        def pad_vote_layer(self):
            return None                             # PAD-2580: DpGlass has the layer over the display

        def dp_layer(self):
            """What of ours is on the display now (PAD-2492: pictures and clips too), or None.  The same layers are the
            same group, as a new one each time would have to be composed again."""
            m = self.shown
            up = m is not None and m["running"]
            if up:
                parts = list(m.get("media_layers") or ()) + [dp_panel(self)]
            elif self.end_clip is not None:
                parts = [self.end_clip[1]]
            else:
                dp_panel(self)
                board = self.pad_board_up()
                parts = [self.pad_board_layer(board)] if board is not None else []
            parts = [p for p in parts if p is not None]
            if len(parts) < 2:
                self.dp_group = None
                return parts[0] if parts else None
            if self.dp_group is None or self.dp_group[0] != parts:
                w, h = _display_size(_state["main"])
                self.dp_group = (parts, DpDmd.GroupedLayer(w, h, parts))
            return self.dp_group[1]

        def pr_flippers_on(self):
            """Nothing: the game turns its flippers on itself as a ball starts, and leaves them as they are when a
            game ends."""

        def write_port(self, scored=None):
            try:
                p = port_report(self.game)
                if scored is not None:
                    p["points_scale_measured"] = {"asked": 1000, "scored": scored, "multiplier": 1,
                                                  "score_call": "game.main.Main.score(game.scoring.ScoringEntry)"}
                with open(self.port_path, "w") as f:
                    json.dump(p, f, indent=1, sort_keys=True)
                log("port report written to %s: %d switches, %d lamps, %d coils, %d sounds, %d game modes, %d fonts%s"
                    % (self.port_path, len(p["switches"]), len(p["lamps"]), len(p["coils"]), len(p["sounds"]),
                       len(p["game_modes"]), len(p["fonts"]), (", points scale %r" % scored) if scored is not None else ""))
            except Exception:
                log("port report failed: %s" % traceback.format_exc())
    return DpRuntime(game, modes, title, port)


def _join(main):
    pm = _pm()
    _state["main"] = main
    g = DpGame(main)
    pm._state["game"] = g
    pm.AV.USE = DpDmd                               # PAD-2492
    modes, title = pm.load_modes(g, pm.MODE_DIR)
    try:
        _stock(g, main)
    except Exception:
        log("the .stock files failed, the game's own modes run as they are: %s" % traceback.format_exc())
    # as padmodes_proc.join: the levels first, access before any row's save writes back
    pm.load_levels(title, pm.MODE_DIR)              # PAD-2130: handicap and difficulty
    pm.load_settings(title, modes)                  # PAD-2367: the modes' own rows
    pm.load_access(title, pm.MODE_DIR)              # PAD-2357: colour-blind inserts and spoken scores
    pm.load_coop(title)                             # PAD-2357: co-op and teams
    pm.load_cards(title)                            # PAD-2496: its awards and characters
    pm.load_comp(title)                             # PAD-2357: competition
    pm.load_idle(title)                             # PAD-2164: the Inactivity Pauses Timers row, before the runtime
    pm.load_quiet(title)                            # PAD-2488: the Quiet Hours row
    pm.load_captions(title, pm.MODE_DIR)            # PAD-2489: a callout's words
    pm.load_practice(title)                         # PAD-2357: practice games
    pm.load_types(title, modes, pm.MODE_DIR)        # PAD-2367: game types and their score tables
    pm.load_sound_rows()                            # PAD-2358: music modes, the operator's saved rows
    pm.AT_CLIPS = ("cdmd",)                         # PAD-2358: a clip is one of the game's own kind
    at = pm.load_attract(title, pm.MODE_DIR)
    bd = pm.make_boards(pm.MODE_DIR)                # PAD-2293: the mode boards; none started here before PAD-2629
    if bd is not None and bd.weeks is not None:
        at["items"] += bd.weeks.items()             # PAD-2629: the week's mode, its leader, last week's winner
    cfg = pm.SND["cfg"]
    extras = bool(at["items"] or cfg is not None or pm.CLIPS["slots"] or pm.CC.C.on)
    pm.ACCESS["volume"] = _voice_volume
    pm._state["initials"] = _entering_initials
    try:
        pm.hook_leds(g)
    except Exception:
        log("colour-blind inserts: off, the LEDs would not take it: %s" % traceback.format_exc())
    port = os.environ.get("PADMODES_PORT", "")
    fd = pm.make_feed(pm.MODE_DIR)
    page = pm.page_wanted()
    import dp
    rl = pm.join_room(getattr(dp.SoundController, "instance", None) or getattr(g, "sound", None), pm.MODE_DIR)  # PAD-2529
    tr = _make_trace(main, title)
    if not modes and not port and fd is None and bd is None and rl is None and not page and not extras and tr is None:
        _state["rt"] = False
        log("no custom modes, no settings and no port report asked for: the game runs stock")
        return
    rt = make_runtime(g, modes, title, port)
    _state["rt"] = rt
    pm._state.update(runtime=rt, made=True)
    if pm.CC.C.on:                                  # PAD-2489
        try:
            _state["captions"] = pm._state["captions"] = pm.make_captions(g, _base(), DpWords)
        except Exception:
            log("captions: off: %s" % traceback.format_exc())
    if page:                                        # the operator's page
        try:
            _state["page"] = pm._state["page"] = make_page(g)      # PAD-2367: the menu closes and arms through it
        except Exception:
            log("settings page: FAIL - %s" % traceback.format_exc())
    if cfg is not None:
        log("sounds: %d of the game's sounds have music modes or sound options" % len(SOUNDS))
        if cfg["shot"] or cfg["attract"]:
            try:
                _state["sounds"] = pm._sounds_class(_base())(g)
            except Exception:
                log("sounds: shot and attract sounds off: %s" % traceback.format_exc())
    if at["items"]:
        try:
            _state["attract"] = make_attract(g, at)
        except Exception:
            log("attract items: off: %s" % traceback.format_exc())
    if fd is not None and fd.path == "/scores":     # PAD-2466: the feed goes to the app, which may have photos
        try:
            pm._state.update(ph_attract=_attract_runs, ph_rows=_high_scores)
            _state["photos"] = pm._state["photos"] = pm.make_photos(g, fd, _base(), DpPhoto)
        except Exception:
            log("photos: off: %s" % traceback.format_exc())
    _hook_game(main, rt)
    main.modes.add(rt)
    log("PadModes joined %s: %d custom mode(s); PadRuntime (dp.mode.Mode, priority %d) beside %d game modes" % (
        type(main).__name__, len(modes), getattr(rt, "priority", PRIORITY), len(main.modes) - 1))
    try:
        ops, glass = _chat_kinds(pm.CHAT)
        pm.join_chat(rt, g, fd, ops, glass)         # PAD-2580: the vote in a streamer's chat
    except Exception:
        log("chat: off: %s" % traceback.format_exc())
    if port:
        rt.write_port()


# ============================================================================ the chat's vote (PAD-2580)
def _mode_of(module, name):
    """The one instance of a mode of the game's, None before the game has made it."""
    return getattr(getattr(sys.modules.get(module), name, None), "instance", None)


def _chat_kinds(CH):
    """padchat_proc's Ops and Glass over dp: the game's own calls for each effect, and the panel over its display."""

    class DpFlips(CH.Flips):
        CALLS = ("enable_flippers", "update_flippers")      # the upper flipper's mode calls the second by itself

        def host(self):
            return self.game.main

        def theirs(self):
            """The game's own flipper modes (reversed, crossed, one button for both) are on."""
            return bool(getattr(_mode_of("game.modes.special_flippers", "SpecialFlippers"), "is_active", False))

        def up(self):
            return bool(getattr(self.game.main, "flippers_enabled", False)) and self.last is not None

    class DpOps(CH.Ops):
        def __init__(self, *a):
            CH.Ops.__init__(self, *a)
            self.flips = DpFlips(self, self.game, self.log)

        def spare(self):
            n = getattr(DpTrough._t(), "num_balls", None)
            try:
                return int(n() if callable(n) else n)
            except Exception:
                return -1

        def extra_way(self):
            """Main.extra_ball gives points in its place once this ball or this game has had all it may."""
            p, eb = self.game.current_player(), _mode_of("game.modes.extraball", "ExtraBall")
            if p is None or eb is None or not hasattr(self.game.main, "extra_ball"):
                return None
            if not (p.game_extraballs < eb.max_eb_total and p.extra_balls < eb.max_eb_per_ball):
                return None

            def go():
                self.game.main.extra_ball()
                eb.update_lamps()
            return go

    class DpGlass(CH.Glass):
        """The panel at the size of the game's own screen, over its dots (a mode's ``fullres_layer``), in the letters of
        its display's fonts: the game has no others."""

        def __init__(self, *a):
            CH.Glass.__init__(self, *a)
            self.words, self.lines = None, {}

        def scale(self):
            """This screen is wide and low: at its height's share the thin letters would be too small to read."""
            return 1.3 * CH.Glass.scale(self)

        def draw(self, view, now):
            import dp
            import pygame
            if self.rt.pad_video is not None:               # it has that layer
                self.layer = None
                return
            if view is None:
                if self.layer is not None and self.rt.fullres_layer is self.layer:
                    self.rt.fullres_layer = None
                self.layer = None
                return
            if self.size is None:
                self.size = tuple(int(x) for x in dp.Display.instance.get_scaled_size())
                self.words = DpWords(self.rt)
                self.log("chat: the panel is drawn at %dx%d" % self.size)
            k = self.k = self.scale()
            self.a = view.a
            # the game dies on a screen with no alpha channel
            self.frame = pygame.Surface((int(CH.PW * k), int(CH.PMOST * k)), pygame.SRCALPHA, 32)
            view.canvas = self
            CH.rows_of(view, now)
            if self.layer is None:
                self.layer = dp.FrameLayer(False, self.frame)
            else:
                self.layer.frame = self.frame
            self.layer.set_target_position(int(self.size[0] - (CH.DESIGN[0] - CH.PX) * k + (1 - view.a) * CH.PSLIDE * k),
                                           int(CH.PY * k))
            self.rt.fullres_layer = self.layer

        def rect(self, x, y, w, h, c, alpha):
            k = self.k
            self.frame.fill(CH.rgb(c) + (int(255 * alpha),), [int(x * k), int(y * k), max(1, int(w * k)), max(1, int(h * k))])

        def line(self, s, high, most):
            """*s* in white, its capitals *high* dots tall, or less when it would pass *most*."""
            import pygame
            if (s, high, most) not in self.lines:
                if len(self.lines) > 200:
                    self.lines.clear()
                g, tall = self.words.glyphs(3)
                s2 = self.words.plain(s)
                out = pygame.Surface((max(1, self.words.wide(s, 3)), tall), pygame.SRCALPHA, 32)
                at = 0
                for ch in s2:
                    if ch in g:
                        out.blit(g[ch], (at, 0))
                        at += g[ch].get_width() + 1
                r = min(high / float(self.words.FONTS[3][1]), most / float(out.get_width()))
                self.lines[(s, high, most)] = pygame.transform.smoothscale(
                    out, (max(1, int(out.get_width() * r)), max(1, int(tall * r))))
            return self.lines[(s, high, most)]

        def text(self, s, x, cy, size, c, most, side):
            import pygame
            k = self.k
            t = self.line(CH.text_of(s, 40), size * 0.72 * k, most * k).copy()
            t.fill(CH.rgb(c) + (int(255 * self.a),), None, pygame.BLEND_RGBA_MULT)
            w = t.get_width()
            self.frame.blit(t, (int(x * k - (0 if side == "left" else w if side == "right" else w / 2)),
                                int(cy * k - t.get_height() / 2)))
    return DpOps, DpGlass


# ============================================================================ the input trace and its replay (PAD-2376)
class _Contacts(object):
    """The switches' contacts, as the board's switch_get_states() has them (1 closed, 0 open), from the game's own
    switches: the simulated board this runs on for a replay answers for none."""

    def __init__(self, main):
        self.main = main

    def switch_get_states(self):
        out = [0] * 256
        for s in _pm()._items(self.main.switches):
            if 0 <= int(s.number) < 256 and s.is_closed():
                out[int(s.number)] = 1
        return out


def _make_trace(main, title):
    """The record of each game (padmodes_proc.py's Trace), in logs/ beside the game's version folder, with a copy of
    its database/. On a replay's rig PAD_SWITCH_FEED is the pipe the record's switch changes come down."""
    pm = _pm()
    here = os.getcwd()                              # the version folder, on the machine and on the rig
    try:
        tr = pm.make_trace(title, pm.MODE_DIR, "dp", os.path.join(os.path.dirname(here), "logs", "pad_input_trace"),
                           os.path.join(here, "database"))
        if tr is None:
            return None
        pm._state["proc"] = _Contacts(main)
        if os.environ.get("PAD_SWITCH_FEED"):
            _state["feed"] = SwitchFeed(os.environ["PAD_SWITCH_FEED"])
        cls = type(main)
        orig = cls.process_event

        def process_event(self, event, *a, **k):
            try:
                kind = event.get("type")
                if kind in (1, 2, 3, 4):            # a switch closed / opened, debounced or not
                    feed = _state["feed"]
                    if feed is not None and feed.on and not feed.feeding:
                        return None                 # a replay: the record alone moves switches
                    if pm._state["trace"] is not None:
                        pm._state["trace"].board_edge(event.get("value"), kind in (1, 3))
            except Exception:
                _trace_off()
            return orig(self, event, *a, **k)
        cls.process_event = process_event
        return tr
    except Exception:
        _trace_off()
        return None


def _trace_off():
    _pm()._state["trace"] = None
    log("input trace: off after an error: %s" % traceback.format_exc())


def _trace_tick():
    pm = _state["pm"]
    tr = pm._state.get("trace") if pm is not None else None
    if tr is None:
        return
    try:
        if tr.say_scores and tr.in_game:
            tr.score_now(pm._all_scores(pm._state["game"]))
        tr.tick()
    except Exception:
        _trace_off()


class SwitchFeed(object):
    """The replay's line to the game (tools/dp_emu/dpreplay.py): `replay 0|1`; `rstate <n,n,...>` the contacts closed as
    the record starts; `rsw <n> <0|1> ...` changes of one moment. Read at each pass of the game's loop, before it."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.rest, self.on, self.feeding = "", False, False
        log("replay: switches come from %s" % path)

    def step(self, main):
        try:
            data = os.read(self.fd, 65536).decode("ascii", "replace")
        except OSError:                             # nothing to read
            return
        if not data:
            return
        lines = (self.rest + data).split("\n")
        self.rest = lines.pop()
        for line in lines:
            try:
                self.order(main, line.split())
            except Exception:
                log("replay: %r: %s" % (line[:80], traceback.format_exc()))

    def order(self, main, p):
        by_num = dict((int(s.number), s) for s in _pm()._items(main.switches))
        if p[:1] == ["replay"]:
            self.on = p[1:] != ["0"]
            log("replay %s" % ("on" if self.on else "off"))
        elif p[:1] == ["rstate"]:
            closed = set(int(n) for n in (p[1] if len(p) > 1 else "").split(",") if n.isdigit())
            for n in sorted(by_num):
                self.move(main, by_num[n], n in closed)
        elif p[:1] == ["rsw"]:
            for n, v in zip(p[1::2], p[2::2]):
                if int(n) in by_num:
                    self.move(main, by_num[int(n)], v != "0")

    def move(self, main, s, closed):
        if bool(s.is_closed()) == closed:
            return
        fast = not getattr(s, "debounce", True)
        self.feeding = True
        try:
            main.process_event({"type": (3 if closed else 4) if fast else (1 if closed else 2), "value": s.number,
                                "time": None})
        finally:
            self.feeding = False


def _stock(g, main):
    """The .stock files: the game's modes score through Main.score(ScoringEntry), so that call is the one changed (a
    new entry with the new points: the game's own entries are shared constants), and dp.mode.Mode's handle_event
    keeps a mode's shots_off switches from it."""
    pm = _pm()
    stock = pm.load_stock(pm.MODE_DIR)
    if not stock:
        return
    import dp.mode
    S = sys.modules.get("game.scoring")

    def with_points(e, n):
        if S is None or not isinstance(e, S.ScoringEntry):
            return e
        return S.ScoringEntry(getattr(e, "name", "PAD .stock"), n, getattr(e, "category", None),
                              getattr(e, "type", None))
    pm.install_stock(g, stock, base=dp.mode.Mode, score_on=(type(main), "score"),
                     entry=(lambda e: getattr(e, "score", None), with_points))


def dp_lines(mode, title, value, lines):
    """An opaque layer of the game's own fonts: *title* small, *value* big, then the small *lines*."""
    import dp
    names = _fonts()
    big = _pick_font(TITLE_FONT, names, TITLE_FONT)
    small = _pick_font(TEXT_FONT, names, TEXT_FONT)
    w, h = _display_size(_state["main"])
    rows = [(small, title), (big, value)] + [(small, t) for t in lines]
    layers = []
    for (f, text), y in zip(rows, _line_tops([f for f, _text in rows], h)):
        t = dp.TextLayer(w // 2, y, _font(mode, f), justify="center")
        t.set_text(str(text))
        layers.append(t)
    layer = dp.GroupedLayer(w, h, layers)
    layer.opaque = True                 # the attract screen stays under it, not through it
    return layer


def make_page(g):
    """The settings page's mode over dp's Mode (its rows, the practice menu, co-op's result), drawn as a dp layer of
    the game's own fonts."""
    pm = _pm()

    class DpPage(pm._page_class(_base())):
        # the colour DMD is narrower than a screen: shorter help lines
        PAGE_HELP = ("LEFT: NEXT   RIGHT: CHANGE", "BOTH: SAVE AND CLOSE")
        PR_HELP = ("FLIPPERS: CHOOSE", "START: PLAY")
        PR_HELP_FOLDERS = ("FLIPPERS: CHOOSE", "BOTH: OPEN   START: PLAY")
        ST_HELP = "FLIPPERS: CHOOSE - BOTH: TAKE IT"

        def pad_show(self, title, value, lines, look=None, hint=""):
            self.shows = ""
            if look and any(pm.place(look, k) for k in ("panel_at", "title_at", "value_at", "timer_at")):    # PAD-2367
                self.layer = dp_boxes(self, pm.place(look, "panel_at"), [
                    (title, look.get("font_title"), pm.place(look, "title_at") or (0, 0, 100, 40)),
                    (value, look.get("font_value"), pm.place(look, "value_at") or (0, 40, 100, 36)),
                    (hint, look.get("font_timer"), pm.place(look, "timer_at") or (0, 78, 100, 22))])
                return
            self.layer = dp_lines(self, title, value, [t for t, _colour in lines] + [x for x in hint.split(" - ") if x])

        def pad_table(self, t, lit):
            """PAD-2367: a score table, in the game's own fonts and their colours; the new place has a mark."""
            look, n = pm.st_look(t), float(t["places"])
            texts = [(pm.st_title(t), look["font_title"], (3, 2, 94, 17))]
            for i, (total, who) in enumerate(t["rows"]):
                y, h = 21 + 77 * i / n, 77 / n * 0.92
                texts += [((">%d." if i == lit else "%d.") % (i + 1), look["font_value"], (2, y, 14, h)),
                          (who, look["font_value"], (18, y, 26, h)), (pm.commas(total), look["font_value"], (46, y, 52, h))]
            self.layer = self.pad_under(dp_boxes(self, pm.place(look, "panel_at"), texts), t["m"].get("dir") or
                                        pm.TYPES["dir"], t["m"]["cfg"].get("score_table_picture"),
                                        t["m"]["cfg"].get("score_table_picture_at"))

        def pad_clear(self):
            self.layer = None
    return DpPage(g)


def _hook_game(main, rt):
    """The game's own calls, as procgame's evt_ events."""
    cls = type(main)

    def wrap(name, before=None, after=None):
        orig = getattr(cls, name, None)
        if orig is None:
            log("the game has no %s: that event never reaches the modes" % name)
            return

        def f(self, *a, **k):
            if before is not None and self is main:
                try:
                    before()
                except Exception:
                    log("%s (before): %s" % (name, traceback.format_exc()))
            r = orig(self, *a, **k)
            if after is not None and self is main:
                try:
                    after()
                except Exception:
                    log("%s (after): %s" % (name, traceback.format_exc()))
            return r
        setattr(cls, name, f)

    def back_in():
        if rt not in main.modes:
            main.modes.add(rt)
        for m in (_state.get("page"), _state.get("sounds"), _state.get("attract"), _state.get("photos"),
                  _state.get("captions")):
            if m is not None and m not in main.modes:
                main.modes.add(m)

    def ball_over(tilted=False):
        """The ball ended, for the runtime and the page (spoken scores)."""
        page = _state.get("page")
        if tilted:
            rt.evt_tilt()
        else:
            rt.evt_ball_ending()
        if page is not None:
            page.evt_tilt_ball_ending() if tilted else page.evt_ball_ending()

    wrap("reset", after=back_in)                   # boot and every game's end empty the mode queue
    wrap("start_button_pressed", before=_regular_game)
    wrap("start_game", before=lambda: (back_in(), rt.evt_game_starting()))
    wrap("ball_starting", after=rt.evt_ball_starting)
    wrap("ball_ended", before=ball_over)
    wrap("game_ended", before=rt.evt_game_ending)
    bs = getattr(sys.modules.get("game.modes.ballsave"), "BallSave", None)
    if bs is not None and hasattr(bs, "ball_saved"):       # PAD-2743: the trough's one call per ball its save gives back
        orig_saved = bs.ball_saved

        def ball_saved(self, *a, **k):
            r = orig_saved(self, *a, **k)
            try:
                rt.evt_ball_saved()
            except Exception:
                log("ball_saved: %s" % traceback.format_exc())
            return r
        bs.ball_saved = ball_saved
    _practice_balls(cls, main)
    t = sys.modules.get("game.modes.tilt")
    tc = getattr(t, "Tilt", None) if t is not None else None
    if tc is not None and hasattr(tc, "tilt"):
        orig_tilt = tc.tilt

        def tilt(self, *a, **k):
            r = orig_tilt(self, *a, **k)
            try:
                ball_over(True)
            except Exception:
                log("tilt: %s" % traceback.format_exc())
            return r
        tc.tilt = tilt
    else:
        log("the game has no game.modes.tilt.Tilt: a tilt ends the modes at the ball's end only")
    log("the game's start_game, ball_starting, ball_ended, game_ended, reset and tilt are the modes' events")


def _regular_game():
    """A start from the practice menu is a regular game.  Holding both flippers opens the game's own "Select a Game Mode"
    under the practice menu, and the flippers move both: a pick could start as the bowling or the wizard game, which
    have none of what the game's modes draw on (PAD-2747)."""
    P = _pm().PRACTICE
    if not (P["open"] or P["armed"]):
        return
    gm = sys.modules["game.modes"]
    if not (gm.Attract.instance.is_active or gm.highscore.HighscoreMatch.instance.is_active):
        return
    if gm.AttractMenu.instance.is_enabled():
        gm.AttractMenu.instance.disable()
    sys.modules["game"].Main.instance.reset_game_mode()


def _practice_balls(cls, main):
    """A practice game is one ball in every kind of game: the bowling and wizard games answer get_balls_per_game with
    a number of their own, not balls_per_game."""
    orig = getattr(cls, "get_balls_per_game", None)
    if orig is None:
        return

    def get_balls_per_game(self, *a, **k):
        if self is main and _pm().pr_plays() is not None and getattr(self, "ball", 0):
            return self.balls_per_game
        return orig(self, *a, **k)
    cls.get_balls_per_game = get_balls_per_game


# ================================================================================================ the panel
def _assets():
    """The game's Assets mode (game.modes.assets): every DMD font of the game's, loaded, as font_<name>."""
    mod = sys.modules.get("game.modes.assets")
    for v in (vars(mod).values() if mod is not None else ()):
        inst = getattr(v, "instance", None) if isinstance(v, type) else None
        if inst is not None and hasattr(inst, "font_19px_clarendon_yellow"):
            return inst
    return None


def _fonts():
    """The game's DMD font names (its Assets mode's font_<name>; else assets/fonts/<name>.txt, as dp.font.Font
    loads them)."""
    a = _assets()
    if a is not None:
        return sorted(k[5:] for k in vars(a) if k.startswith("font_"))
    try:
        import dp
        d = dp.Main.asset_file("assets/fonts/")
    except Exception:
        d = "assets/fonts/"
    try:
        return sorted(n[:-4] for n in os.listdir(d) if n.endswith(".txt"))
    except OSError:
        return []


#: the panel's fonts when the mode names none: the game's own message popup's, and its 10 px gold-on-white
TITLE_FONT, TEXT_FONT = "19px_clarendon_yellow", "10px_cambriabold_white"


_loaded = {}        # font name -> the font we loaded


def _font(rt, name):
    """The game's loaded font of that name, else one loaded for us."""
    a = _assets()
    f = getattr(a, "font_" + name, None) if a is not None else None
    if f is None:
        f = _loaded.get(name)
    if f is None:
        import dp
        f = _loaded[name] = dp.Font(rt, name)
        f.load()
    return f


def _font_height(name):
    import re
    nums = [int(x) for x in re.findall(r"\d+", name)]
    return nums[0] if nums else 0


_ink = {}           # font name -> (the first row its capitals, digits and commas use, the row after the last)


def _font_ink(name):
    """The rows of a font's cell its capitals, digits and commas are drawn in. The name's px is the letters' size
    only: 19px_clarendon_yellow draws them in rows 4 to 28 of a 35-row cell. The font is a .cdmd picture, 10 cells
    wide from the space on, 4 bytes a pixel with the opacity first. asset_file's True asks for the path, not the open file."""
    if name not in _ink:
        ink = (0, _font_height(name) or 10)
        try:
            import dp
            import struct
            with open(dp.Main.asset_file("assets/fonts/%s/%s.cdmd" % (name, name), True), "rb") as f:
                head = f.read(16)
                _frames, w, h = struct.unpack("<3I", head[4:16])
                px, cell = bytearray(f.read(w * h * 4)), w // 10
            rows = [y for ch in "N0," for y in range(cell)
                    if max(px[(((ord(ch) - 32) // 10 * cell + y) * w + (ord(ch) - 32) % 10 * cell) * 4:][:cell * 4:4]) > 110]
            if head[:4] == b"dmd\0" and rows:
                ink = (min(rows), max(rows) + 1)
        except Exception as e:
            log("font %s: its letter rows could not be read (%s), its name's size is used" % (name, e))
        _ink[name] = ink
    return _ink[name]


def _line_tops(fonts, h, gap=4):
    """Where to put one line of text per font so the letters stand *gap* rows apart, the block centred in *h*."""
    inks = [_font_ink(f) for f in fonts]
    y = max(0, (h - sum(b - a for a, b in inks) - gap * (len(inks) - 1)) // 2)
    tops = []
    for a, b in inks:
        tops.append(y - a)
        y += b - a + gap
    return tops


def _pick_font(want, names, default):
    for n in (want, default):
        if n and n in names:
            return n
    return names[0] if names else None


def _font_for(rt, name, names, text, w, h):
    """PAD-2367: the game's fonts have fixed sizes, so a placed text gets the tallest one of *name*'s family (its
    letters and colour) whose letters fit a box *w* by *h*; the smallest when none does."""
    family = name.split("px_", 1)[-1]
    face = family.rsplit("_", 1)[0]
    got = [n for n in names if n.split("px_", 1)[-1] == family] or [name]
    if len(got) < 2:                              # one size of that colour: the same letters in another
        got += [n for n in names if n not in got and n.split("px_", 1)[-1].rsplit("_", 1)[0] == face]
    got.sort(key=lambda n: (_font_ink(n)[1] - _font_ink(n)[0], n != name))
    best = got[0]
    for n in got:
        a, b = _font_ink(n)
        if b - a <= h and _font(rt, n).size(text)[0] <= w and (_font_ink(best) != (a, b) or n == name):
            best = n
    return best


def dp_boxes(mode, at, texts):
    """PAD-2367: an opaque screen of (text, wanted font, box in percent of the panel *at*) texts, each fitted to its box."""
    import dp
    names = _fonts()
    w, h = _display_size(_state["main"])
    px, py, pw, ph = [a * b / 100.0 for a, b in zip(at or (0, 0, 100, 100), (w, h, w, h))]
    layers = []
    for text, want, b in texts:
        if not text:
            continue
        bx, by, bw, bh = px + pw * b[0] / 100.0, py + ph * b[1] / 100.0, pw * b[2] / 100.0, ph * b[3] / 100.0
        name = _font_for(mode, _pick_font(want, names, TEXT_FONT), names, text, bw, bh)
        ink = _font_ink(name)
        t = dp.TextLayer(int(bx + bw / 2), int(by + (bh - (ink[1] - ink[0])) / 2) - ink[0], _font(mode, name), justify="center")
        t.set_text(str(text))
        layers.append(t)
    layer = dp.GroupedLayer(w, h, layers)
    layer.opaque = True
    return layer


def dp_placed(rt, m, secs, names, big, small, w, h):
    """PAD-2367: the texts of a mode that places its panel: each in its own box, in percent of the panel. A mode that
    places only the panel keeps the two lines, in the panel's box."""
    import dp
    pm, cfg = _pm(), m["cfg"]
    at = pm.place(cfg, "panel_at") or (0, 0, 100, 100)
    px, py, pw, ph = [a * b / 100.0 for a, b in zip(at, (w, h, w, h))]
    total, left = pm.commas(m["total"]), str(secs) if secs >= 0 else ""
    texts = [("title", str(m["title"]).upper(), big, (0, 0, 100, 60)), ("value", total, small, (0, 60, 65, 40)),
             ("timer", left, small, (65, 60, 35, 40))]
    if not any(pm.place(cfg, k + "_at") for k, _t, _f, _b in texts):
        texts = [texts[0], ("value", total + (("   " + left) if left else ""), small, (0, 60, 100, 40))]
    layers = []
    for k, text, font, default in texts:
        if not text:
            continue
        b = pm.place(cfg, k + "_at") or default
        bx, by, bw, bh = px + pw * b[0] / 100.0, py + ph * b[1] / 100.0, pw * b[2] / 100.0, ph * b[3] / 100.0
        name = _font_for(rt, font, names, text, bw, bh)
        ink = _font_ink(name)
        t = dp.TextLayer(int(bx + bw / 2), int(by + (bh - (ink[1] - ink[0])) / 2) - ink[0], _font(rt, name), justify="center")
        t.set_text(text)
        layers.append(t)
    return dp.GroupedLayer(w, h, layers)


def _display_size(main):
    try:    # dp's DisplayController draws on a surface of dp.Display.instance.size
        w, h = sys.modules["dp"].Display.instance.size
        if int(w) > 0 and int(h) > 0:
            return int(w), int(h)
    except Exception:
        pass
    for obj in (main, getattr(sys.modules.get("dp"), "DisplayController", None)):
        inst = getattr(obj, "instance", obj)
        for a, b in (("dmd_width", "dmd_height"), ("width", "height")):
            w, h = getattr(inst, a, 0), getattr(inst, b, 0)
            if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
                return w, h
    return 128, 32


#: the name's box over the middle of the screen, where the game counts the score, and the two texts in it
NAME_PANEL = {"panel_at": "14 6 72 68", "value_at": "3 6 94 28", "title_at": "3 38 94 58"}


def dp_names(rt):
    """PAD-2467: "PLAYER 2" over the player's name, large, on a solid box; None when none is up."""
    import dp
    import pygame
    nm = getattr(_pm()._state.get("feed"), "names", None)
    if nm is None or not nm.banner:
        rt.dp_name = None
        return None
    if getattr(rt, "dp_name", None) is None or rt.dp_name[0] != nm.banner:
        names = _fonts()
        big, small = _pick_font(TITLE_FONT, names, TITLE_FONT), _pick_font(TEXT_FONT, names, TEXT_FONT)
        if big is None:
            return None
        m = {"cfg": NAME_PANEL, "title": nm.banner[1], "total": "PLAYER %d" % nm.banner[0]}
        w, h = _display_size(_state["main"])
        box = pygame.Surface((w, h), pygame.SRCALPHA, 32)
        at = _pm().place(NAME_PANEL, "panel_at")
        box.fill((0, 0, 0, 255), [int(a * b / 100.0) for a, b in zip(at, (w, h, w, h))])
        rt.dp_name = (nm.banner, dp.GroupedLayer(w, h, [dp.FrameLayer(False, box),
                                                        dp_placed(rt, m, -1, names, big, small, w, h)]))
    return rt.dp_name[1]


def dp_over(rt, boxes):
    """PAD-2369: padmodes_proc's over_boxes (a blocks mode's gauge or menu) on this display: the boxes on a surface,
    the texts in the game's own fonts (their colour is the font's own: the box behind it says which is picked)."""
    import dp
    import pygame
    names = _fonts()
    w, h = _display_size(_state["main"])
    box = pygame.Surface((w, h), pygame.SRCALPHA, 32)
    layers = [dp.FrameLayer(False, box)]
    for bx, by, bw, bh, c, text in boxes:
        bx, by, bw, bh = bx * w / 100.0, by * h / 100.0, bw * w / 100.0, bh * h / 100.0
        if text is None:
            box.fill(c, [int(bx), int(by), max(1, int(bw)), max(1, int(bh))])
        elif text:
            name = _font_for(rt, _pick_font(TEXT_FONT, names, TEXT_FONT), names, text, bw, bh)
            ink = _font_ink(name)
            t = dp.TextLayer(int(bx + bw / 2), int(by + (bh - (ink[1] - ink[0])) / 2) - ink[0], _font(rt, name), justify="center")
            t.set_text(str(text))
            layers.append(t)
    return dp.GroupedLayer(w, h, layers)


def dp_lines_panel(rt, m, secs, scr):
    """PAD-2369: the panel of a mode whose blocks write lines, turn the panel off or put a number of theirs in it:
    the panel in what the lines (four at most) leave of the display, the lines under it."""
    import dp
    names = _fonts()
    big, small = _pick_font(TITLE_FONT, names, TITLE_FONT), _pick_font(TEXT_FONT, names, TEXT_FONT)
    w, h = _display_size(_state["main"])
    on, prog, lines = scr
    rows = [lines[k][0] for k in sorted(lines) if lines[k][0]][:4]
    layers, top = [], 100 - 17 * len(rows)
    if on and big is not None:
        cfg = dict(m["cfg"])
        if not _pm().place(cfg, "panel_at"):
            cfg["panel_at"] = "0 0 100 %d" % top
        layers.append(dp_placed(rt, {"cfg": cfg, "title": m["title"], "total": m["total"] if prog is None else prog},
                                secs, names, big, small, w, h))
    if rows:
        layers.append(dp_over(rt, [(0, top + 17 * i, 100, 17, None, t) for i, t in enumerate(rows)]))
    return dp.GroupedLayer(w, h, layers) if layers else None


def dp_panel(rt):
    """PadRuntime's layer: the running mode's title, points and seconds left, in the game's own fonts; None when
    no mode of ours shows (or its panel is none)."""
    import dp
    m = rt.shown
    if m is None or not m["running"] or m["cfg"].get("panel", "middle") == "none":
        rt.dp_panel = None
        return None
    secs = int(max(0.0, m["left"]) + 0.999) if m["seconds"] > 0 else -1
    p = rt.dp_panel
    scr = rt.blocks.screen(m)
    if scr[2] or not scr[0] or scr[1] is not None:                        # PAD-2369
        key = (m["title"], m["total"], secs, scr[0], scr[1], sorted(scr[2].items()))
        if p is None or p["file"] != ("lines", m["file"]) or p["key"] != key:
            p = rt.dp_panel = {"file": ("lines", m["file"]), "key": key, "layer": dp_lines_panel(rt, m, secs, scr)}
        return p["layer"]
    if p is None or p["file"] != m["file"]:
        names = _fonts()
        big = _pick_font(m["cfg"].get("font_title") or m["cfg"].get("font"), names, TITLE_FONT)
        small = _pick_font(m["cfg"].get("font_text"), names, TEXT_FONT)
        if big is None:
            log("%s: the game has no DMD fonts: no panel" % m["name"])
            return None
        w, h = _display_size(_state["main"])
        placed = any(_pm().place(m["cfg"], k) for k in ("panel_at", "title_at", "value_at", "timer_at"))    # PAD-2367
        y, y2 = _line_tops([big, small], h)
        top = dp.TextLayer(w // 2, y, _font(rt, big), justify="center")
        low = dp.TextLayer(w // 2, y2, _font(rt, small), justify="center")
        p = rt.dp_panel = {"file": m["file"], "key": None, "top": top, "low": low,
                           "placed": (names, big, small, w, h) if placed else None,
                           "layer": dp.GroupedLayer(w, h, [top, low])}
        log("%s: panel on the game's display (%dx%d): fonts %s / %s" % (m["name"], w, h, big, small))
    key = (m["title"], m["total"], secs)
    if key != p["key"]:
        p["key"] = key
        if p["placed"]:
            p["layer"] = dp_placed(rt, m, secs, *p["placed"])
            return p["layer"]
        p["top"].set_text(str(m["title"]).upper())
        p["low"].set_text(_pm().commas(m["total"]) + (("   %d" % secs) if secs >= 0 else ""))
    return p["layer"]


# ================================================================================================ the port report
def port_report(game):
    main = game.main
    import dp

    def names(coll):
        out = []
        for it in _pm()._items(coll):
            n = getattr(it, "name", None)
            if n and n not in out:
                out.append(n)
        return out

    sws = list(_pm()._items(main.switches))
    sws.sort(key=lambda s: (0, s.number, s.name) if isinstance(getattr(s, "number", None), int) else (1, 0, s.name))
    lamps = names(getattr(main, "leds", None)) + [n for n in names(getattr(main, "lamps", None))]
    sc = getattr(dp, "SoundController", None)
    sounds = sorted((getattr(getattr(sc, "instance", None), "sounds", None) or {}).keys())
    modes, types, live = [], {}, []
    for k, mod in sorted(sys.modules.items()):
        if not k.startswith("game.modes") or mod is None:
            continue
        for v in vars(mod).values():
            inst = getattr(v, "instance", None) if isinstance(v, type) else None
            if inst is not None and isinstance(inst, dp.mode.Mode) and type(inst).__name__ not in types:
                live.append(inst)
                modes.append(type(inst).__name__)
                types[type(inst).__name__] = [0, int(getattr(inst, "priority", 0) or 0)]
    modes.sort()
    return {
        "engine": "dp", "runtime": _pm().VERSION, "game_class": type(main).__name__,
        "display": list(_display_size(main)), "screen": "dp_display_controller",
        "switches": [s.name for s in sws], "switch_ids": dict((s.name, getattr(s, "number", "")) for s in sws),
        "switch_labels": dict((s.name, getattr(s, "label", None) or s.name) for s in sws),
        "lamps": lamps, "sounds": sounds, "voice_lines": 0, "sound_paths": {}, "music": [],
        "game_modes": modes, "game_mode_types": types, "fonts": _fonts(), "font_files": {},
        "coils": names(getattr(main, "coils", None)),
        "stock_scan": _pm().stock_scan(live, dp.mode.Mode, type(main), [s.name for s in sws], ("game", "main", "instance")),
        "running_modes": _pm()._running_modes(main, _state.get("rt") or None),
    }
