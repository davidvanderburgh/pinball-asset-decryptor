"""padmodes_proc.py - PAD's custom mode runtime for Spooky's P-ROC titles (SkeletonGame on
pyprocgame, Python 2.7): Rick and Morty (PAD-1420; the PAD-1387 probe made into the runtime) and
Alice Cooper's Nightmare Castle (PAD-1421: its screen is a Unity player, see "Alice Cooper's screen").
Written so Python 3 reads it too (the app's tests drive its mode logic with a stand-in game).

HOW IT GETS INTO THE GAME.  The update carries this file as ``pad/padmodes_proc.py`` (with an
empty ``pad/__init__.py`` and the mode folder ``pad/modes``) in the game's folder, and ONE line
added to the folder's ``config.yaml``:

    pinproc_class: pad.padmodes_proc.PinPROC

procgame's GameController.create_pinproc() builds the board object from that key through
procgame.util.get_class(), which ``__import__``s ``pad.padmodes_proc`` from the game's folder
(sys.path[0]: the machine runs ``python RMGame.pyc`` from it) before the game has built anything.
PinPROC() hands back the machine's own ``pinproc.PinPROC``: the game drives the same board it
always did.  The caller's frame holds the game; once its __init__ is over (run_proc_game calls
game.run_loop) the runtime adds ONE mode of ours, PadRuntime: an AdvancedMode of type Game,
which SkeletonGame adds itself at every game start and takes out at the game's end.  No game
file changes but config.yaml; a stock update brings the stock config.yaml back, and the modes
are out.

WHAT IT RUNS: every ``pad/modes/*.mode`` (title.cfg + *.mode, the JJP keys tools/jjp_emu/MODES.md
describes; the ones taken here are mkspkmodes.py's KEYS):

  start / start_count   the game's switches that start it, and how many hits it takes
  shots / points        the switches that score while it runs, and what each scores
  seconds               how long it runs (0: until the ball ends)
  complete / complete_points   shots that complete it, and the bonus for that
  sound_start/_shot/_complete/_end   the game's own sounds (game.sound: a voice goes to the
                                     voice channel, queued behind what it is saying)
  title, panel, fonts, colors        a panel over the game's screen, in the game's HD fonts (Alice
                                     Cooper: the game's own text on its Unity player, no fonts)

Switches: the game's own switch handlers (add_switch_handler, active), only while a ball is in
play (not tilted, no service mode); ours never stop a switch for the game's modes.  Points go
through the game's own RMGame.score, which applies the playfield multiplier and rounds up to
100, as for the game's own awards.  A mode ends on time, on completion, at the end of the ball
(evt_ball_ending), on tilt (evt_tilt) and when the game ends; start counts reset at every new
game.  ``pad/modes/off`` turns them all off.

WHAT IT NEVER DOES: raise into the game.  Every step is guarded; a failure is logged and the
game runs stock.  SkeletonGame keeps only a weakref to a mode (notifyOfNewMode), so this module
holds PadRuntime itself (an unheld one was collected and Start crashed the game).

PADMODES_PORT=<file>: also write the title's port report there (switches with their labels,
lights, the sounds of config/asset_list.yaml, the game's modes, the HD fonts) and, at the first
ball of a game, measure the points scale (one 1,000-point game.score) into it.
Log: PAD_MODES_LOG, else pad/padmodes.log (else /tmp/pad_modes.log).
"""
import json
import os
import re
import struct
import sys
import time
import traceback
import types as _types
import weakref

VERSION = "1"
_HERE = os.path.dirname(os.path.abspath(__file__))
MODE_DIR = os.path.join(_HERE, "modes")
try:                                    # PAD-1675: a video mode's play (beside this file in pad/)
    from . import padvideo_proc as PV
except (ImportError, ValueError):
    try:
        import padvideo_proc as PV
    except ImportError:                 # loaded as a lone file (the tests): its sibling by path
        _pv = os.path.join(_HERE, "padvideo_proc.py")
        if sys.version_info[0] < 3:
            import imp
            PV = imp.load_source("padvideo_proc", _pv)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padvideo_proc", _pv)
            PV = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(PV)
try:                                    # PAD-2039: modes made of blocks (padblocks_proc.py)
    from . import padblocks_proc as PBK
except (ImportError, ValueError):
    try:
        import padblocks_proc as PBK
    except ImportError:
        _pb = os.path.join(_HERE, "padblocks_proc.py")
        if sys.version_info[0] < 3:
            import imp
            PBK = imp.load_source("padblocks_proc", _pb)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padblocks_proc", _pb)
            PBK = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(PBK)
try:                                    # PAD-2495: a mode's own code (padcode_proc.py)
    from . import padcode_proc as CODE
except (ImportError, ValueError):
    try:
        import padcode_proc as CODE
    except ImportError:
        _pc = os.path.join(_HERE, "padcode_proc.py")
        if sys.version_info[0] < 3:
            import imp
            CODE = imp.load_source("padcode_proc", _pc)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padcode_proc", _pc)
            CODE = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(CODE)
try:                                    # PAD-2367: the game's sounds and the balls (padmix_proc.py)
    from . import padmix_proc as MX
except (ImportError, ValueError):
    try:
        import padmix_proc as MX
    except ImportError:
        _pm = os.path.join(_HERE, "padmix_proc.py")
        if sys.version_info[0] < 3:
            import imp
            MX = imp.load_source("padmix_proc", _pm)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padmix_proc", _pm)
            MX = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(MX)
try:                                    # PAD-2487: the game's own modes held off (padhold_proc.py)
    from . import padhold_proc as HO
except (ImportError, ValueError):
    try:
        import padhold_proc as HO
    except ImportError:
        _ph = os.path.join(_HERE, "padhold_proc.py")
        if sys.version_info[0] < 3:
            import imp
            HO = imp.load_source("padhold_proc", _ph)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padhold_proc", _ph)
            HO = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(HO)
try:                                    # PAD-2747: the game's own modes in a practice game (padown_proc.py)
    from . import padown_proc as OWN
except (ImportError, ValueError):
    try:
        import padown_proc as OWN
    except ImportError:
        _po = os.path.join(_HERE, "padown_proc.py")
        if sys.version_info[0] < 3:
            import imp
            OWN = imp.load_source("padown_proc", _po)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padown_proc", _po)
            OWN = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(OWN)
try:                                    # PAD-2375: American Pinball's titles whose screen and sound are apiav's (padapiav.py)
    from . import padapiav as AV
except (ImportError, ValueError):
    try:
        import padapiav as AV
    except ImportError:
        _pa = os.path.join(_HERE, "padapiav.py")
        if sys.version_info[0] < 3:
            import imp
            AV = imp.load_source("padapiav", _pa)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padapiav", _pa)
            AV = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(AV)
try:                                    # PAD-2489: the words of a callout (padcaptions.py)
    from . import padcaptions as CC
except (ImportError, ValueError):
    try:
        import padcaptions as CC
    except ImportError:
        _pc = os.path.join(_HERE, "padcaptions.py")
        if sys.version_info[0] < 3:
            import imp
            CC = imp.load_source("padcaptions", _pc)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padcaptions", _pc)
            CC = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(CC)
try:                                    # PAD-2529: room lights (padlights_proc.py)
    from . import padlights_proc as RL
except (ImportError, ValueError):
    try:
        import padlights_proc as RL
    except ImportError:
        _pl = os.path.join(_HERE, "padlights_proc.py")
        if sys.version_info[0] < 3:
            import imp
            RL = imp.load_source("padlights_proc", _pl)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padlights_proc", _pl)
            RL = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(RL)
try:                                    # PAD-2580: the vote in a streamer's chat (padchat_proc.py)
    from . import padchat_proc as CHAT
except (ImportError, ValueError):
    try:
        import padchat_proc as CHAT
    except ImportError:
        _pt = os.path.join(_HERE, "padchat_proc.py")
        if sys.version_info[0] < 3:
            import imp
            CHAT = imp.load_source("padchat_proc", _pt)
        else:
            import importlib.util
            _spec = importlib.util.spec_from_file_location("padchat_proc", _pt)
            CHAT = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(CHAT)
MX.use(PV)
PLACES = {"top": 0.04, "middle": 0.36, "bottom": 0.68}
#: the priority of our mode: above every game mode that may stop a switch (the game's own go
#: up to 9000, service mode; its tilt mode is 99998 and must stay above us)
PRIORITY = 9500
_state = {"game": None, "made": False, "runtime": None, "log": None, "trace": None, "proc": None, "feed": None,
          "boards": None}


# ============================================================================ log
def log(msg):
    line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    for p in _log_paths():
        try:
            with open(p, "a") as f:
                f.write(line)
            _state["log"] = p
            break
        except (IOError, OSError):
            continue
    tr = _state["trace"]
    if tr is not None:
        tr.mode_line(msg)


def _log_paths():
    if _state["log"]:
        return [_state["log"]]
    env = os.environ.get("PAD_MODES_LOG")
    return [env] if env else [os.path.join(_HERE, "padmodes.log"), "/tmp/pad_modes.log"]


# ============================================================================ random clips (PAD-2135)
# Stern's random clips on a P-ROC game: one of the game's clips plays one of several at random, the game's own among
# them, and none again until all have played.  The app's Write puts the extras (converted to the clip's own format)
# in ``modes/clips/`` with ``modes/clips.cfg``: a line a clip, TAB-separated, its path in the game then the files.
# These games load every clip once at boot (procgame's AssetManager.loadIntoCache: the frames, or a streaming
# MovieLayer that keeps the file open), so a swap of the file would pick once a boot.  Instead each extra is loaded
# beside the clip under a key of its own, and the clip's key, looked up when the game plays it, gives the pick.
# tools/jjp_emu/padclips.h is the same for the C runtimes; the rules match it.
CLIPS_CFG = "clips.cfg"
CLIPS_STICKY = 1.5                     # seconds: a lookup again for the same play gets the same layer
CLIPS = {"slots": [], "keys": {}, "paths": {}, "hooked": False}


def load_clips(mode_dir):
    """Read <mode_dir>/clips.cfg: [(path tail "/a/b.mp4", [full paths of the extras])]."""
    path = os.path.join(mode_dir, CLIPS_CFG)
    slots = []
    try:
        text = _read(path)
    except (IOError, OSError):
        return slots
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        tail = "/" + parts[0].lstrip("/")
        files = []
        for f in parts[1:]:
            full = os.path.join(mode_dir, "clips", f)
            if f and "/" not in f and os.path.isfile(full):
                files.append(full)
            elif f:
                log("random clips: %s is missing; left out" % full)
        if files and len(tail) > 1:
            slots.append((tail, files))
    log("random clips: %d clip(s) play one of several (%s)" % (len(slots), path))
    return slots


class ClipBag(object):
    """One clip's picks: 0 is the game's own, 1.. the extras; a shuffle bag, as padclips.h's pcl_map."""

    def __init__(self, name, n, rand=None, clock=None):
        import random
        self.name, self.n, self.left, self.last, self.last_t = name, n, [], -1, -1e9
        self.rand = rand or random.Random()
        self.clock = clock or time.time

    def pick(self):
        t = self.clock()
        if self.last < 0 or t - self.last_t > CLIPS_STICKY:
            if not self.left:
                self.left = list(range(self.n))
            k = self.left.pop(self.rand.randrange(len(self.left)))
            log("random clips: %s plays %s (%d of %d)" % (self.name, "the game's own" if k == 0 else "extra %d" % k,
                                                         k + 1, self.n))
            self.last = k
        self.last_t = t
        return self.last


def _clip_slot(path):
    p = os.path.abspath(path).replace("\\", "/")
    for tail, files in CLIPS["slots"]:
        if p.endswith(tail):
            return tail, files
    return None


def hook_clips(mode_dir=None):
    """Patch procgame's asset manager before the game builds it (its __init__ makes the board first)."""
    if CLIPS["hooked"]:
        return
    CLIPS["hooked"] = True
    CLIPS["slots"] = load_clips(mode_dir or MODE_DIR)
    if not CLIPS["slots"]:
        return
    from procgame import assetmanager
    am = assetmanager.AssetManager
    orig = am.loadIntoCache

    def loadIntoCache(self, key, frametime=1, file=None, *a, **k):
        r = orig(self, key, frametime, file, *a, **k)
        try:
            hit = file and _clip_slot(self.dmd_path + file)
            if hit:
                keys = [key]
                for i, full in enumerate(hit[1]):
                    alt = "%s\0pad2135_%d" % (key, i + 1)
                    orig(self, alt, frametime, os.path.relpath(full, self.dmd_path or "."), *a, **k)
                    keys.append(alt)
                CLIPS["paths"][key] = self.dmd_path + file
                CLIPS["keys"][key] = (keys, ClipBag(hit[0][1:], len(keys)))
                _swap_lookup(self.animations)
        except Exception:
            log("random clips: %s stays the game's own: %s" % (key, traceback.format_exc()))
        return r
    am.loadIntoCache = loadIntoCache


def _clips_safe():
    try:
        hook_clips()
    except Exception:
        log("random clips: off, the game's own play: %s" % traceback.format_exc())


def _swap_lookup(anims):
    """The game's lookup of a clip's key gives the pick (the asset table is a dict subclass of procgame's)."""
    cls = type(anims)
    if getattr(cls, "_pad_clips", False):
        return
    base_get = cls.__getitem__

    def __getitem__(self, key):
        try:
            ent = CLIPS["keys"].get(key)
        except TypeError:                                  # a key that can't be hashed: the dict's own error
            ent = None
        if ent is not None and not (TH["clips"] and th_clip_on(CLIPS["paths"].get(key, ""))):      # PAD-2497
            key = ent[0][ent[1].pick()]
        return base_get(self, key)
    cls.__getitem__ = __getitem__
    cls._pad_clips = True


# ============================================================================ themes (PAD-2497)
# modes/themes.cfg and modes/themes/ (plugins/mode_themes.py writes them): a second look for the game, the settings
# page's Theme row.  Theme 1 is the game as it was written.  Every picture procgame draws from a file comes through
# sdl2_DisplayManager.load_texture into a Frame; the frames whose picture a theme has are remembered, and a change of
# theme gives each its new texture (Frame.pySurface), so every layer that shares one follows.  Only the pictures on
# now are in memory.  A clip that streams (Rick and Morty's NXPMovie) is played by its file's name: the name changes.
THEMES_CFG = "themes.cfg"
TH_ROW = "Theme"
TH_BUDGET = 0.05                # seconds of a pass for changing pictures (attract slows for the few seconds it takes)
TH = {"names": [], "at": 1, "pics": {}, "clips": {}, "music": {}, "frames": [], "movies": [], "due": [], "path": "",
      "t0": 0.0, "n": 0, "bad": 0, "player": ""}


# PAD-2577: a theme with dates is worn on those days, every year (core/theme_dates.py is the reference). Which one is
# settled once, as the game starts. "kept" is the operator's own pick: it is what the settings file goes on saying while
# a dated theme is worn, so the next start after its dates is the usual look. The Theme row left on another theme is a
# pick, and holds until the dates that run today are over: skip {theme: the day its run began}. The same for its music.
CAL = {"dates": [], "today": 0, "on": 0, "kept": 1, "skip": {}, "music": 0, "auto": 0, "mkept": 1, "mskip": {}}
CAL_YEAR = 2024                 # an earlier year is a clock nobody set: no theme by date


def _cal_in_year(md, y):
    return 228 if md == 229 and (y % 4 or (y % 100 == 0 and y % 400)) else md


def cal_began(today, a, b):
    """The day (yyyymmdd) the run of the dates *a*..*b* (mmdd) that *today* falls in began, 0 outside them."""
    y, md = divmod(today, 10000)
    f, t = _cal_in_year(a, y), _cal_in_year(b, y)
    if f <= t:
        got = y if f <= md <= t else 0
    else:
        got = y if md >= f else y - 1 if md <= t else 0
    return got * 10000 + _cal_in_year(a, got) if got else 0


def cal_runs():
    """[(theme, the day its run began)] of the dates that hold today, the one to wear first."""
    runs = [(t, cal_began(CAL["today"], a, b)) for t, a, b in CAL["dates"] if 2 <= t <= len(TH["names"])]
    return [r for r in runs if r[1]] if CAL["today"] else []


def _cal_skips(text):
    out = {}
    for one in str(text or "").split(","):
        t, _, day = one.partition(":")
        if to_int(t) and to_int(day):
            out[to_int(t)] = to_int(day)
    if CAL["today"]:                    # those of dates that are over are let go
        out = dict(r for r in cal_runs() if out.get(r[0]) == r[1])
    return out


def cal_start(got):
    """The theme today puts on, over the operator's saved one (TH["at"])."""
    CAL["kept"], CAL["on"] = TH["at"], 0
    if not CAL["dates"]:
        return
    now = time.localtime()
    CAL["today"] = now.tm_year * 10000 + now.tm_mon * 100 + now.tm_mday if now.tm_year >= CAL_YEAR else 0
    CAL["skip"], CAL["mskip"] = _cal_skips(got.get("theme_skip")), _cal_skips(got.get("music_skip"))
    if not CAL["today"]:
        log("themes by date: the machine's clock says %d, so it was never set: no theme is put on by date" % now.tm_year)
        return
    for t, day in cal_runs():
        if CAL["skip"].get(t) == day:
            log("themes by date: today is %d, in theme %d's dates, but the operator has picked since they began"
                % (CAL["today"], t))
            continue
        CAL["on"] = TH["at"] = t
        log("themes by date: today is %d: theme %d is worn (the operator's pick, theme %d, is kept)"
            % (CAL["today"], t, CAL["kept"]))
        return
    log("themes by date: today is %d: no theme is put on by date" % CAL["today"])


def cal_music(saved, count):
    """The music mode to start in: the dated theme's own, or the operator's *saved* one."""
    CAL["mkept"], m = saved, TH["music"].get(CAL["on"], 0)
    if CAL["on"] and 1 <= m <= count and CAL["on"] not in CAL["mskip"]:
        CAL["music"] = CAL["auto"] = m
        return m
    return saved


def _cal_text(key, skip):
    return "%s = %s\n" % (key, ",".join("%d:%d" % r for r in sorted(skip.items()))) if skip else ""


def theme_settings_text():
    """The Theme row's lines of pad_settings.cfg: the operator's pick, never the theme worn only for its dates."""
    if not th_rows_on():
        return ""
    at, skip = TH["at"], dict(CAL["skip"])
    if CAL["on"]:
        if at == CAL["on"]:
            at = CAL["kept"]
        else:
            skip.update(cal_runs())
    return "theme = %d\n" % at + _cal_text("theme_skip", skip)


def cal_music_text(mode):
    skip = dict(CAL["mskip"])
    if CAL["on"] and CAL["music"] and TH["at"] == CAL["on"]:
        if mode == CAL["music"]:
            mode = CAL["mkept"]
        else:
            skip.update(cal_runs())
    return "musicmode = %d\n" % mode + _cal_text("music_skip", skip)


def load_themes(mode_dir):
    """Read <mode_dir>/themes.cfg and the operator's saved theme into TH; False when there are none."""
    path = os.path.join(mode_dir, THEMES_CFG)
    try:
        lines = _read(path).splitlines()
    except (IOError, OSError):
        return False
    files = [0, 0]
    for line in lines:
        c = line.split("\t")
        if len(c) < 3 or line.startswith("#"):
            continue
        if c[0] == "names":
            TH["names"] = c[2].split("|")
        elif c[0] == "dates":
            if len(c) > 3:
                CAL["dates"].append((to_int(c[1]), to_int(c[2]), to_int(c[3])))       # PAD-2577
        elif c[0] == "music":
            TH["music"][to_int(c[1])] = to_int(c[2])
        elif c[0] == "player":
            TH["player"] = c[2]
        elif c[0] in ("picture", "clip") and len(c) > 3:
            full, tail = os.path.join(mode_dir, "themes", c[3]), "/" + c[2].lstrip("/")
            if "/" in c[3] or not os.path.isfile(full):
                log("themes: %s is missing; left out" % full)
                continue
            files[c[0] == "clip"] += 1
            by = TH["pics" if c[0] == "picture" else "clips"].setdefault(tail.rsplit("/", 1)[1], {})
            by.setdefault(tail, {})[to_int(c[1])] = full
    if len(TH["names"]) < 2:
        return False
    TH["path"] = settings_path(mode_dir)
    got = {}
    if os.path.isfile(TH["path"]):
        try:
            got = parse(_read(TH["path"]))
        except Exception:
            pass
    v = to_int(got.get("theme"), 1)
    TH["at"] = v if 1 <= v <= len(TH["names"]) else 1
    cal_start(got)                                                   # PAD-2577
    log("themes: %s; %d picture(s), %d clip(s), %d with music; theme %d (%s) on" % (
        " / ".join(TH["names"]), files[0], files[1], len(TH["music"]), TH["at"], TH["names"][TH["at"] - 1]))
    return True


def th_rows_on():
    return len(TH["names"]) > 1


def _th_of(kind, path):
    """{theme: file} for the game's file at *path*, or None."""
    p = str(path).replace("\\", "/")
    by = TH[kind].get(p.rsplit("/", 1)[-1])
    if by:
        p = os.path.abspath(p).replace("\\", "/")
        for tail in by:
            if p.endswith(tail):
                return by[tail]
    return None


def _th_note(frame, path, op):
    """A frame of the game's: remembered when a theme has a picture for it."""
    files = _th_of("pics", path)
    if files:
        TH["frames"].append((weakref.ref(frame), path, files, op, [files.get(TH["at"])]))
        if len(TH["frames"]) % 500 == 0:
            TH["frames"] = [x for x in TH["frames"] if x[0]() is not None]


def hook_themes(mode_dir=None):
    """Patch procgame before the game is built (as the clips are), so its first loads are the saved theme's."""
    global th_apply
    if not load_themes(mode_dir or MODE_DIR):
        return
    if TH["player"] == "apiav":
        th_apply = pl_links
        return
    if TH["pics"]:
        from procgame.dmd import animation, sdl2_displaymanager
        dm, an = sdl2_displaymanager.sdl2_DisplayManager, animation.Animation
        load, one = dm.load_texture, getattr(an, "load_single_frame", None)
        fill = an.populate_from_image_file

        def load_texture(self, fname, *a, **k):
            files = _th_of("pics", fname)
            mine = files and files.get(TH["at"])
            if mine:
                try:
                    return load(self, mine, *a, **k)
                except Exception:
                    log("themes: %s can't be read; the game's own shows: %s" % (mine, traceback.format_exc()))
            return load(self, fname, *a, **k)

        def populate_from_image_file(self, path, f=None, composite_op=None, *a, **k):
            r = fill(self, path, f, composite_op, *a, **k)
            if self.frames:
                _th_note(self.frames[-1], path, composite_op)
            return r

        def load_single_frame(self, idx):
            r = one(self, idx)
            _th_note(r, self.filenames[idx], getattr(self, "composite_op", None))
            return r
        TH["load"] = load
        dm.load_texture, an.populate_from_image_file = load_texture, populate_from_image_file
        if one is not None:
            an.load_single_frame = load_single_frame
    if TH["clips"]:
        from procgame.dmd import layers
        mv = getattr(layers, "NXPMovie", None)
        if mv is None:
            log("themes: this game's clips are not played from files; they stay its own")
            return
        init = mv.__init__

        def __init__(self, filename, *a, **k):
            files = _th_of("clips", filename)
            init(self, (files and files.get(TH["at"])) or filename, *a, **k)
            if files:
                # The player takes no weak reference (it is compiled): one that only this list still has is let go here.
                TH["movies"] = [x for x in TH["movies"] if sys.getrefcount(x[0]) > 2]
                TH["movies"].append((self, filename, files))
        mv.__init__ = __init__


def pl_links(t=None):
    """An apiav title's pictures, clips and sounds are played by another program, from the folder of links avtheme.sh
    made for it: each link to the theme's (or the music mode's) file, or to the game's own.  What the player has read
    already stays until the next power-on."""
    tree, n, want = "/tmp/pad-avtheme-%d" % os.getuid(), 0, {}
    for by in list(TH["pics"].values()) + list(TH["clips"].values()):
        for tail, files in by.items():
            want[tail.split("assets/", 1)[-1]] = files.get(TH["at"])
    if SND["cfg"] and SND["cfg"]["player"]:
        for (m, key), full in SND["cfg"]["set"].items():
            rel = key.split("assets/", 1)[-1]
            want[rel] = full if m == SND["mode"] else want.get(rel)
    try:
        real = _read(os.path.join(tree, ".pad_real")).strip()
        for rel, new in want.items():
            link, new = os.path.join(tree, rel), new or os.path.join(real, rel)
            inside = os.path.realpath(os.path.dirname(link)).startswith(os.path.realpath(tree))   # never the game's own
            if inside and os.path.islink(link) and os.readlink(link) != new:
                os.symlink(new, link + ".pad")
                os.rename(link + ".pad", link)
                n += 1
        log("themes: %d of the screen player's files changed (theme %d, music mode %d)" % (n, TH["at"], SND["mode"]))
    except (IOError, OSError) as e:
        log("themes: the screen player keeps its files until the next power-on: %s" % e)


def _themes_safe():
    try:
        hook_themes()
    except Exception:
        TH["names"] = []
        log("themes: off, the game looks as it always does: %s" % traceback.format_exc())


def th_clip_on(path):
    """Whether the theme on now has a clip of its own for *path* (it goes before the random ones)."""
    files = _th_of("clips", path) if TH["clips"] else None
    return bool(files and files.get(TH["at"]))


def th_put(i):
    """Theme i + 1 on: its music mode now, its clips from their next frame, its pictures a few a pass."""
    TH["at"] = t = i + 1
    m = TH["music"].get(t)
    if m and snd_rows_on() and m <= len(SND["cfg"]["names"]):
        SND["mode"] = CAL["auto"] = m
    elif CAL["on"] and SND["mode"] == CAL["auto"]:      # PAD-2577: the dated theme's music goes with it
        SND["mode"] = CAL["mkept"]
    TH["movies"] = [x for x in TH["movies"] if sys.getrefcount(x[0]) > 2]
    for mv, own, files in TH["movies"]:
        new = files.get(t) or own
        if mv.filename == new:
            continue
        try:
            mv.reset()                      # the player of the old file, back at its start for the next time
        except Exception:
            pass
        mv.filename = new
    TH["frames"] = [x for x in TH["frames"] if x[0]() is not None]
    TH["due"] = [x for x in TH["frames"] if x[4][0] != x[2].get(t)]
    TH["t0"], TH["n"], TH["bad"] = time.time(), len(TH["due"]), 0
    log("themes: theme %d (%s)" % (t, TH["names"][i]))
    if th_apply:
        th_apply(t)


th_apply = None                 # another framework's own way to change the pictures (padmodes_dp.py)


def th_tick():
    """The pictures still to change, for TH_BUDGET of this pass (the game's own thread, where textures are made)."""
    from procgame.dmd import sdl2_displaymanager
    dm, end = sdl2_displaymanager.sdl2_DisplayManager.inst(), time.time() + TH_BUDGET
    while TH["due"]:
        ref, own, files, op, on = TH["due"].pop()
        frame, new = ref(), files.get(TH["at"])
        if frame is not None and on[0] != new:
            try:
                frame.pySurface = TH["load"](dm, new or own, op)
                on[0] = new
            except Exception:
                TH["bad"] += 1
                log("themes: %s can't be read; the picture stays as it is" % (new or own))
        if time.time() >= end:
            break
    if not TH["due"]:
        log("themes: theme %d's pictures are on (%d changed, %d could not be) in %d ms" % (
            TH["at"], TH["n"] - TH["bad"], TH["bad"], (time.time() - TH["t0"]) * 1000))


def theme_rows():
    return [(TH_ROW, list(TH["names"]), TH["at"] - 1, th_put)] if th_rows_on() else []


# ============================================================================ music modes and sounds (PAD-2134)
# The Audio tab's music modes and sound options on a P-ROC game: modes/sounds.cfg and modes/sounds/ (the grammar is
# in tools/jjp_emu/MODES.md, "Music modes and sounds"; plugins/mode_sounds.py writes them).  procgame's
# SoundController keeps a sound by key (register_sound / register_music, from the game's asset list); the key's file
# tells which of the cfg's sounds it is.  Patched on the class before the game is built, as the clips are, so every
# registration is seen and LightShows' wrap of the game's own sound object still sees the game's key.  When the game
# plays a key that has a file of ours for the music mode now, ours is registered beside it under a key of its own
# (at the game's volume times the mode's loudness) and that key plays instead.  Shots and the flipper buttons in
# attract play through a mode of ours (PadSounds).
SOUNDS_CFG = "sounds.cfg"
SOUNDS_DIR = "sounds"
SND_MAX = 8                     # music modes
SND_DB = 12                     # the LOUDNESS rows: -12 .. +12 dB
SND_LAST = 5                    # a jukebox song: none of the last five again
SND_ROW = "Music Mode"
SND = {"cfg": None, "mode": 1, "loud": [0] * (SND_MAX + 1), "keys": {}, "bags": {}, "songs": [], "hooked": False,
       "busy": 0, "orig": {}, "rand": None, "att_t": -1e9, "att_k": 0, "mode_obj": None,
       "now": None, "paths": {}}      # PAD-2639, for the light shows: our file on as the music, a music key's own file


def parse_sounds(text):
    """sounds.cfg text -> the lines by kind (plugins/mode_sounds.py parse(), the reference)."""
    out = {"names": [], "set": {}, "turn": {}, "random": set(), "mturn": {}, "mrandom": set(), "shot": [],
           "attract": [], "agap": 0, "jpool": {}, "jsong": [], "player": ""}
    for line in str(text or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        f = line.rstrip("\r\n").split("\t")
        k, a = f[0], f[1:]
        try:
            if k == "modes":
                out["names"] = a[1].split("|")[:min(int(a[0]), SND_MAX)]
            elif k == "player":
                out["player"] = a[0]
            elif k == "set":
                out["set"][(int(a[0]), a[1])] = a[2]
            elif k == "turn":
                out["turn"][a[0]] = a[1:]
            elif k == "random":
                out["random"].add(a[0])
            elif k == "mturn":
                out["mturn"][(int(a[0]), a[1])] = a[2:]
            elif k == "mrandom":
                out["mrandom"].add((int(a[0]), a[1]))
            elif k == "shot":
                out["shot"].append((a[0], a[1], a[2] if len(a) > 2 else ""))
            elif k == "attract":
                out["attract"].append(a[0])
            elif k == "agap":
                out["agap"] = int(a[0])
            elif k == "jpool":
                out["jpool"][a[0]] = a[1:]
            elif k == "jsong":
                out["jsong"].append((a[0], int(a[1]), a[2]))
        except (IndexError, ValueError):
            continue
    return out


def sound_matches(key, path):
    """The game's sound at *path* is the cfg's *key*: the key is the path's end, case ignored."""
    key = str(key).replace("\\", "/").strip("/").lower()
    path = str(path).replace("\\", "/").lower()
    return bool(key) and (path == key or path.endswith("/" + key))


def load_sounds(mode_dir):
    """Read <mode_dir>/sounds.cfg with each file as its full path (a missing one left out); None when none."""
    path = os.path.join(mode_dir, SOUNDS_CFG)
    if not os.path.isfile(path):
        return None
    try:
        c = parse_sounds(_read(path))
    except (IOError, OSError):
        return None
    bad = []

    def full(f):
        p = os.path.join(mode_dir, SOUNDS_DIR, f)
        if f and "/" not in f and os.path.isfile(p):
            return p
        bad.append(f)
        return None
    c["set"] = dict((k, full(f)) for k, f in c["set"].items() if full(f))
    for kind in ("turn", "mturn"):
        c[kind] = dict((k, [full(f) for f in fs if full(f)]) for k, fs in c[kind].items())
        c[kind] = dict((k, fs) for k, fs in c[kind].items() if fs)
    c["shot"] = [(sw, full(f), md) for sw, f, md in c["shot"] if full(f)]
    c["attract"] = [full(f) for f in c["attract"] if full(f)]
    c["jsong"] = [(p, max(1, min(3, w)), full(f)) for p, w, f in c["jsong"] if full(f)]
    for f in sorted(set(bad)):
        log("sounds: %s is missing; left out" % os.path.join(mode_dir, SOUNDS_DIR, f))
    log("sounds: %d music mode(s) (%s), %d sound(s) changed by a mode, %d in turn, %d shot sound(s), %d flipper "
        "sound(s) in attract, %d jukebox song(s) (%s)" % (
            len(c["names"]), " / ".join(c["names"]) or "the game's own", len(c["set"]),
            len(c["turn"]) + len(c["mturn"]), len(c["shot"]), len(c["attract"]), len(c["jsong"]), path))
    return c


class SoundTurn(object):
    """One game sound's turn list: 0 is the game's own (or the music mode's file), 1.. the files.  In turn, the
    game's own first; or at random, never the same twice in a row."""

    def __init__(self, n, at_random, rand=None):
        import random
        self.n, self.at_random, self.k = n, at_random, -1
        self.rand = rand or random.Random()

    def pick(self):
        if not self.at_random or self.n < 2:
            self.k = (self.k + 1) % self.n
        elif self.k < 0:
            self.k = self.rand.randrange(self.n)
        else:
            k = self.rand.randrange(self.n - 1)
            self.k = k + 1 if k >= self.k else k
        return self.k


def draw_song(songs, last, rand):
    """*songs* [(weight 1-3, file)], *last* the indexes played lately: the next song's index, drawn by weight
    (3 Common, 2 Normal, 1 Rare) from all but the last five (fewer when there are fewer songs)."""
    keep = min(SND_LAST, len(songs) - 1)
    recent = last[-keep:] if keep > 0 else []
    cand = [i for i in range(len(songs)) if i not in recent]
    r = rand.randrange(sum(songs[i][0] for i in cand))
    for i in cand:
        r -= songs[i][0]
        if r < 0:
            return i
    return cand[-1]


def _snd_rand():
    if SND["rand"] is None:
        import random
        SND["rand"] = random.Random()
    return SND["rand"]


def _snd_turn(tag, files, at_random):
    bag = SND["bags"].get(tag)
    if bag is None or bag.n != len(files):
        bag = SND["bags"][tag] = SoundTurn(len(files), at_random, _snd_rand())
    return files[bag.pick()]


def sound_choice(path):
    """(our file or None for the game's own, what it is) for the game's sound at *path*, in the music mode now.
    A jukebox mark first, then the mode's own turn list, the mode's file, the turn list of every mode."""
    c, m = SND["cfg"], SND["mode"]
    if c is None:
        return None, ""
    for pool, keys in sorted(c["jpool"].items()):
        songs = [(w, f) for p, w, f in c["jsong"] if p == pool]
        if songs and any(sound_matches(k, path) for k in keys):
            i = draw_song(songs, SND["songs"], _snd_rand())
            SND["songs"] = (SND["songs"] + [i])[-SND_LAST:]
            return songs[i][1], "jukebox song"
    base = None
    for (mm, key), f in sorted(c["set"].items()):
        if mm == m and sound_matches(key, path):
            base = f
            break
    for (mm, key), files in sorted(c["mturn"].items()):
        if mm == m and sound_matches(key, path):
            return _snd_turn(("m", m, key), [base] + files, (m, key) in c["mrandom"]), \
                ("at random" if (m, key) in c["mrandom"] else "in turn")
    if base:
        return base, "the mode's sound"
    for key, files in sorted(c["turn"].items()):
        if sound_matches(key, path):
            return _snd_turn(("t", key), [None] + files, key in c["random"]), \
                ("at random" if key in c["random"] else "in turn")
    return None, ""


def _snd_wanted(path):
    c = SND["cfg"]
    keys = [k for _m, k in c["set"]] + list(c["turn"]) + [k for _m, k in c["mturn"]]
    for ks in c["jpool"].values():
        keys += ks
    return any(sound_matches(k, path) for k in keys)


def snd_gain(m=None):
    """The loudness of music mode *m* (the one now by default) as a volume factor."""
    db = SND["loud"][SND["mode"] if m is None else m]
    return 10.0 ** (db / 20.0)


def _music_tracks(e):
    """A music key's tracks: one dict on some procgames, a list of them on others (Rick and Morty's)."""
    return [t for t in (e if isinstance(e, list) else [e]) if isinstance(t, dict)]


def _snd_objs(e):
    """A sound key's objects: under "sound_list" on some procgames, the entry itself a list on others (Houdini's)."""
    return list(e.get("sound_list") or ()) if isinstance(e, dict) else list(e or ())


def _snd_vol(s, vol):
    if hasattr(s, "volume"):            # Houdini's loads a sound late, and at this volume
        s.volume = vol
    s.set_volume(vol)


SND_LIKE = ("sound_type", "duck", "duck_speed", "unduck_speed", "unduck_duration_offset")


def _snd_alt(snd, key, ent, full):
    """Our file registered beside the game's *key* (once), at the game's volume times the mode's loudness: its key."""
    kind, base = ent[1], ent[2]
    alt = "%s\0pad2134_%s" % (key, os.path.basename(full))
    store = getattr(snd, "music" if kind == "music" else "sounds", None)
    if store is None:
        return None
    if alt not in store:
        if kind == "music":
            k = {}
            if "streaming" in ent[3]:
                k["streaming_load"] = ent[3]["streaming"]
            SND["orig"]["register_music"](snd, alt, full, **k)
        else:
            SND["orig"]["register_sound"](snd, alt, full, is_voice=ent[3].get("is_voice", False))
    if alt not in store:
        return None                     # sound off on this machine (procgame registers nothing)
    vol = min(1.0, base * snd_gain())
    if kind == "music":
        for e in _music_tracks(store[alt]):
            e["volume"] = vol
            if e.get("sound_obj") is not None:
                e["sound_obj"].set_volume(vol)
    else:
        own = _snd_objs(store.get(key))
        for s in _snd_objs(store[alt]):
            for a in SND_LIKE:          # a voice stays a voice, a ducking sound ducks
                if own and hasattr(s, a) and hasattr(own[0], a):
                    setattr(s, a, getattr(own[0], a))
            _snd_vol(s, vol)
    return alt


def _snd_note(snd, kind, key, path):
    """After the game registers *key*: its file and volume, if the cfg changes it."""
    if not isinstance(key, basestring if sys.version_info[0] < 3 else str) or "\0pad2134_" in key:
        return
    if not _snd_wanted(os.path.abspath(path)):
        return
    base, extra = 1.0, {}
    try:
        if kind == "music":
            e = _music_tracks(snd.music[key])[0]
            base = float(e.get("volume") if e.get("volume") is not None else 1.0)
            extra["streaming"] = e.get("sound_obj") is None
        else:
            e = snd.sounds[key]
            extra["is_voice"] = bool(isinstance(e, dict) and e.get("is_voice"))
            s = _snd_objs(e)[0]
            base = float(s.volume if hasattr(s, "volume") else s.get_volume())
    except Exception:
        pass
    SND["keys"][key] = (os.path.abspath(path), kind, base, extra)


def _snd_swap(snd, n, a, k):
    """The game plays a key: ours in its place when the music mode now has one (the arguments, changed)."""
    key = a[0] if a else k.get("key")
    try:
        ent = SND["keys"].get(key)
    except TypeError:
        return a, k
    if ent is None:
        return a, k
    full, what = sound_choice(ent[0])
    if not full:
        return a, k
    alt = _snd_alt(snd, key, ent, full)
    if alt is None:
        return a, k
    log("sounds: %s -> %s (music mode %d, %s)" % (key, os.path.basename(full), SND["mode"], what))
    if n == "play_music":
        SND["now"] = (os.path.basename(full), SND["mode"])
    if a:
        return (alt,) + tuple(a[1:]), k
    k = dict(k)
    k["key"] = alt
    return a, k


def hook_sounds(mode_dir=None):
    """Patch procgame's SoundController before the game builds it."""
    if SND["hooked"]:
        return
    SND["hooked"] = True
    SND["cfg"] = load_sounds(mode_dir or MODE_DIR)
    bare = SND["cfg"] is None or SND["cfg"]["player"]   # an apiav title: another program plays them (pl_links)
    if bare and not os.path.isfile(os.path.join(mode_dir or MODE_DIR, "lights.show")):
        return
    from procgame import sound as pg_sound
    cls = pg_sound.SoundController

    def wrapped(f, n):                  # each wrap its own call (a closure in the loop would share the last)
        def wrap(self, *a, **k):
            if n.startswith("register_"):
                r = f(self, *a, **k)
                try:
                    key = a[0] if a else k.get("key")
                    path = a[1] if len(a) > 1 else k.get("music_file" if n == "register_music" else "sound_file")
                    if path and n == "register_music":
                        SND["paths"][key] = path
                    if path and not bare:
                        _snd_note(self, "music" if n == "register_music" else "sound", key, path)
                except Exception:
                    log("sounds: %s: %s" % (n, traceback.format_exc()))
                return r
            if n == "play_music" and not SND["busy"]:
                SND["now"] = None
            if not SND["busy"]:         # play() hands a voice to play_voice(): one pick a play
                try:
                    a, k = _snd_swap(self, n, a, k)
                except Exception:
                    log("sounds: %s plays the game's own: %s" % (n, traceback.format_exc()))
            SND["busy"] += 1
            try:
                return f(self, *a, **k)
            finally:
                SND["busy"] -= 1
        return wrap
    for nm in ("register_music",) if bare else ("register_sound", "register_music", "play", "play_voice", "play_music"):
        orig = cls.__dict__.get(nm) or getattr(cls, nm, None)
        if orig is None:
            log("sounds: this game's SoundController has no %s" % nm)
            continue
        SND["orig"][nm] = orig
        setattr(cls, nm, wrapped(orig, nm))


def _sounds_safe():
    try:
        hook_sounds()
    except Exception:
        log("sounds: off, the game's own play: %s" % traceback.format_exc())
    try:
        hook_captions()                 # PAD-2489
    except Exception:
        log("captions: off: %s" % traceback.format_exc())


def snd_rows_on():
    return SND["cfg"] is not None and len(SND["cfg"]["names"]) > 1


def load_sound_rows():
    """The operator's saved MUSIC MODE and LOUDNESS rows (pad_settings.cfg, after load_levels)."""
    if not snd_rows_on():
        return
    names = SND["cfg"]["names"]
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    v = to_int(got.get("musicmode"), 1)
    SND["mode"] = cal_music(v if 1 <= v <= len(names) else 1, len(names))      # PAD-2577: the dated theme's
    for m in range(1, len(names) + 1):
        v = to_int(got.get("mloud%d" % m), 99)
        SND["loud"][m] = v if -SND_DB <= v <= SND_DB else 0
    log("sounds: music mode %d (%s), loudness %s (%s)" % (
        SND["mode"], names[SND["mode"] - 1], " ".join("%+d" % SND["loud"][m] for m in range(1, len(names) + 1)),
        LEVELS["path"] if got else "nothing saved"))


def sound_rows():
    """The page's MUSIC MODE row and a LOUDNESS row a music mode."""
    if not snd_rows_on():
        return []
    names = SND["cfg"]["names"]

    def put_m(i):
        SND["mode"] = i + 1
        if SND["cfg"]["player"]:
            pl_links()
    rows = [(SND_ROW, list(names), SND["mode"] - 1, put_m)]
    if SND["cfg"]["player"]:            # it plays the files as loud as they are: no Loudness rows
        return rows
    vals = ["%+d dB" % x if x else "0 dB" for x in range(-SND_DB, SND_DB + 1)]
    for m in range(1, len(names) + 1):
        def put_l(i, m=m):
            SND["loud"][m] = i - SND_DB
        rows.append(("Mode %d Loudness" % m, vals, SND["loud"][m] + SND_DB, put_l))
    return rows


def sound_settings_text():
    if not snd_rows_on():
        return ""
    return cal_music_text(SND["mode"]) + "".join(
        "mloud%d = %d\n" % (m, SND["loud"][m]) for m in range(1, len(SND["cfg"]["names"]) + 1))


def _snd_play_file(game, full, why):
    """One of our files on its own (a shot, a flipper in attract), at the mode's loudness.  A game on another
    framework plays it its own way (SND["play_file"]: padmodes_dp.py)."""
    if SND.get("play_file"):
        return SND["play_file"](full, why)
    snd = getattr(game, "sound", None)
    reg = SND["orig"].get("register_sound")
    if snd is None or reg is None:
        return
    alt = "pad2134\0%s" % os.path.basename(full)
    store = getattr(snd, "sounds", None)
    if store is None:
        return
    if alt not in store:
        reg(snd, alt, full)
    if alt not in store:
        return
    for s in _snd_objs(store[alt]):
        _snd_vol(s, min(1.0, snd_gain()))
    log("sounds: %s -> %s (music mode %d)" % (why, os.path.basename(full), SND["mode"]))
    snd.play(alt)


def make_sounds_mode(game):
    from procgame.game.advancedmode import AdvancedMode
    return _sounds_class(AdvancedMode)(game)


KEYS_PRIORITY = 40000            # above the game's switch monitor (32767), below its tilt (99998)


def _keys_class(base):
    class PadKeys(base):
        """The buttons a video mode or an open menu takes, before any of the game's modes hears them."""

        def __init__(self, game, rt, video, menu):
            super(PadKeys, self).__init__(game=game, priority=KEYS_PRIORITY, mode_type=getattr(base, "Manual", 3))
            self.names = []
            for what, names, down, up in (("video mode", video, rt.pad_swallow, rt.pad_swallow),
                                          ("menu", menu, rt.pad_menu_down, rt.pad_menu_up)):
                for n in names:
                    try:
                        self.add_switch_handler(name=n, event_type="active", delay=None, handler=down)
                        self.add_switch_handler(name=n, event_type="inactive", delay=None, handler=up)
                        self.names.append(n)
                    except Exception:
                        log("%s button %s: no such switch on this game" % (what, n))
    return PadKeys


def _sounds_class(base):
    class PadSounds(base):
        """Shot sounds (a switch, in one of the game's modes or any time) and the flipper buttons' sounds in attract."""

        def __init__(self, game):
            super(PadSounds, self).__init__(game=game, priority=PRIORITY + 40, mode_type=getattr(base, "System", 1))
            c = SND["cfg"]
            names = dict((sw.name.lower(), sw.name) for sw in _items(game.switches))
            self.shots = {}
            for sw, full, md in c["shot"]:
                n = names.get(sw.lower())
                if n is None:
                    log("sounds: this game has no switch %s; its shot sound is left out" % sw)
                    continue
                self.shots.setdefault(n, []).append((full, md))
            for n in self.shots:
                self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.shot)
            self.flips = []
            if c["attract"]:
                self.flips = [n for n in _flipper_names(game) if n]
                for n in self.flips:
                    self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.flip)
            q = getattr(game, "modes", None)
            if q is not None and self not in q:
                q.add(self)
            log("sounds: %d switch(es) play shot sounds; flipper sounds in attract on %s" % (
                len(self.shots), " and ".join(self.flips) or "no buttons"))

        def shot(self, sw):
            try:
                running = [x.lower() for x in _running_modes(self.game, self)]
                for full, md in self.shots.get(sw.name, ()):
                    if not md or md.lower() in running:
                        _snd_play_file(self.game, full, "%s hit%s" % (sw.name, (" in " + md) if md else ""))
                        break
            except Exception:
                log("sounds: shot %s: %s" % (sw.name, traceback.format_exc()))
            return None

        def flip(self, sw):
            try:
                page = _state.get("page")
                if _in_game(self.game) or (page is not None and getattr(page, "open", False)):
                    return None
                now = time.time()
                if now - SND["att_t"] < SND["cfg"]["agap"]:
                    return None
                at = SND["cfg"]["attract"]
                full = at[SND["att_k"] % len(at)]
                SND["att_k"] += 1
                SND["att_t"] = now
                _snd_play_file(self.game, full, "%s in attract" % sw.name)
            except Exception:
                log("sounds: flipper %s: %s" % (sw.name, traceback.format_exc()))
            return None
    return PadSounds


def join_sounds(game, mode_dir):
    """At join: the operator's rows, then the shot and attract sounds' mode."""
    hook_sounds(mode_dir)
    if SND["cfg"] is None:
        return
    load_sound_rows()
    if not SND.get("play_file"):         # The Big Lebowski loads its sounds after this
        log("sounds: %d of the game's sounds have music modes or sound options" % len(SND["keys"]))
    if SND["cfg"]["shot"] or SND["cfg"]["attract"]:
        try:
            SND["mode_obj"] = make_sounds_mode(game)
        except Exception:
            log("sounds: shot and attract sounds off: %s" % traceback.format_exc())


# ============================================================================ the way in
def PinPROC(machine_type, *a, **k):
    """procgame's pinproc_class: the machine's own board object, with our hook set."""
    import pinproc
    proc = pinproc.PinPROC(machine_type, *a, **k)
    try:
        game = sys._getframe(1).f_locals.get("self")    # GameController.create_pinproc
        _state["game"] = game
        log("loaded: PadModes runtime %s from %s into %s (%s)"
            % (VERSION, __file__, type(game).__name__, sys.argv[0]))
        _hook_run_loop(game)
    except Exception:
        log("hook failed, the game runs stock: %s" % traceback.format_exc())
        _health()
        return proc
    _themes_safe()                                   # PAD-2497
    _clips_safe()
    _sounds_safe()                                   # PAD-2134
    _health()
    _state["proc"] = proc
    return _TraceProc(proc)


def attach():
    """PAD-2155: the way in for a game whose config.yaml is not in its update (American Pinball: the
    machine's is /game/local_config/config.yaml): the loader at the top of the game's launcher calls
    this once procgame.game is imported, before the game is built. GameController.create_pinproc,
    which every game's __init__ calls, then hands the game to us as PinPROC() does, whatever board
    class the config names (the machine's P3-ROC, or the emulator's FakePinPROC)."""
    import procgame.game
    gc = procgame.game.GameController
    if getattr(gc, "_pad_modes_attached", False):
        return
    orig = gc.create_pinproc

    def create_pinproc(self, *a, **k):
        proc = orig(self, *a, **k)
        if _state["game"] is None:
            try:
                _state["game"] = self
                log("loaded: PadModes runtime %s from %s into %s (%s)"
                    % (VERSION, __file__, type(self).__name__, sys.argv[0]))
                _hook_run_loop(self)
                _themes_safe()                       # PAD-2497
                _clips_safe()
                _sounds_safe()                       # PAD-2134
                _health()
                _state["proc"] = proc
                return _TraceProc(proc)
            except Exception:
                log("hook failed, the game runs stock: %s" % traceback.format_exc())
        return proc
    gc.create_pinproc = create_pinproc
    gc._pad_modes_attached = True


class _TraceProc(object):
    """The board object procgame gets: the machine's own, with each switch change it reports noted for
    the input trace (PAD-1806) before the game hears it."""

    def __init__(self, real):
        object.__setattr__(self, "_real", real)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_real"), name, value)

    def get_events(self, *a, **k):
        events = object.__getattribute__(self, "_real").get_events(*a, **k)
        if TH["due"]:                               # PAD-2497
            try:
                th_tick()
            except Exception:
                TH["due"] = []
                log("themes: the pictures stay as they are: %s" % traceback.format_exc())
        tr = _state["trace"]
        if tr is not None:
            try:
                for e in events or ():
                    t = e.get("type")
                    if t in (1, 2, 3, 4):           # a switch closed / opened, debounced or not
                        tr.board_edge(e.get("value"), t in (1, 3))
                if tr.say_scores and tr.in_game:
                    tr.score_now(_all_scores(_state["game"]))
                tr.tick()
            except Exception:
                _state["trace"] = None
                log("input trace: off after an error: %s" % traceback.format_exc())
        return events


def _health():
    """PAD-1796: the switch and coil counts and the crash record, whether or not a mode is set up: the
    makers' shared ones (padvm_proc.py's Health over padvm_py.so, both beside this file). They write
    pad_health.log every 60 s and pad_crash.log here, next to padmodes.log; their own notes go to padvm.log."""
    p = os.path.join(_HERE, "padvm_proc.py")
    if not os.path.isfile(p):
        return
    if os.environ.get("PADVM_DIR") and os.path.abspath(os.environ["PADVM_DIR"]) != _HERE:
        return              # PAD-2155: a video mode's runtime (pad/vm) is in the game too and counts already
    try:
        os.environ["PADVM_DIR"] = _HERE
        with open(p) as f:
            code = compile(f.read(), p, "exec")
        exec(code, {"__name__": "padvm_health", "__file__": p})
    except Exception:
        log("health: not counting: %s" % traceback.format_exc())


def _hook_run_loop(game):
    orig = game.run_loop

    def run_loop(*a, **k):
        try:
            join(game)
        except Exception:
            log("the modes failed, the game runs stock: %s" % traceback.format_exc())
        return orig(*a, **k)

    game.run_loop = run_loop      # run_proc_game: game = game_class(); game.run_loop(...)


# ============================================================================ light shows (PAD-2139)
# The Expression lights tab's shows (lights.show, lightshow.py beside this file: Stern's CAB FX arithmetic) on the
# game's cabinet LEDs.  A show starts when the game plays its song (game.sound.play_music with that music key) and
# ends with it (stop_music, another song, or the music no longer busy); the colours go through the game's own LED
# controller at our priority and are handed back after.  It runs from game.tick, so attract has shows too.
class LightShows(object):
    def __init__(self, game, ls, lights, shows):
        self.game, self.ls, self.lights, self.shows = game, ls, lights, shows
        self.leds = []                 # (index into lights, led name)
        self.cur, self.t0, self.painted, self.last = -1, 0.0, {}, 0.0
        self.logged, self.heard, self.snd = 0, 0, None

    def resolve(self):
        g = self.game
        self.ctl = getattr(g, "LEDs", None)
        for k, (_lane, _side, _u, name) in enumerate(self.lights):
            led = _item(getattr(g, "leds", None), name)
            if led is not None and self.ctl is not None:
                self.leds.append((k, led.name))
        log("light shows: %d of %d lights on this machine" % (len(self.leds), len(self.lights)))

    def hook_sound(self):
        """Wrap the game's sound object's music calls (again when the game makes itself a new one)."""
        snd = self.snd = getattr(self.game, "sound", None)
        if snd is None:
            return
        me = self

        def wrapped(f, n):              # each wrap its own call (a closure in the loop would share the last)
            def wrap(*a, **k):
                r = f(*a, **k)
                try:
                    me.music(n, (a[0] if a else k.get("key")) if n == "play_music" else None)
                except Exception:
                    log("light shows: %s failed: %s" % (n, traceback.format_exc()))
                return r
            return wrap
        for nm in ("play_music", "stop_music", "fadeout_music"):
            orig = getattr(snd, nm, None)
            if orig is not None:
                setattr(snd, nm, wrapped(orig, nm))

    def hook(self):
        me, snd = self, self.game.sound
        self.hook_sound()
        orig_tick = self.game.tick

        def tick(*a, **k):
            try:
                me.tick()
            except Exception:
                log("light shows: tick failed: %s" % traceback.format_exc())
                me.cur = -1
            return orig_tick(*a, **k)
        self.game.tick = tick           # run_loop calls self.tick() every pass
        for s in self.shows:
            if s.song and s.song not in [self.ls.key(n) for m in (getattr(snd, "music", {}) or {}) for n in self.names(m)]:
                log("light show \"%s\": this game has no music %s" % (s.name, s.song))
            elif s.song:
                log("light show \"%s\" plays with %s" % (s.name, s.song))

    def names(self, key):
        """What a show may call the song: the game's name for it, then its file (the tab lists the game's files)."""
        path = SND["paths"].get(key)
        return [key] + ([os.path.basename(path)] if path else [])

    def music(self, what, key):
        if what == "play_music":
            played, mode = SND["now"] or ("", 1)        # PAD-2639: our file in its place, and its music mode
            i = -1
            for n in self.names(key):
                i = self.ls.find(self.shows, n, mode, played) if i < 0 else i
            if i < 0 and self.heard < 12:
                self.heard += 1
                log("light shows: the game plays %s, a song no show has" % key)
            if self.cur >= 0:
                self.stop("its song played again" if i == self.cur else "another song began")
            if i >= 0:
                self.cur, self.t0, self.logged = i, time.time(), 0
                log("light show \"%s\" on: its song started (%s%s)" % (self.shows[i].name, key,
                                                                            " as " + played if played else ""))
        elif self.cur >= 0:
            self.stop("the game stopped its song")

    def stop(self, why):
        s, el = self.shows[self.cur], time.time() - self.t0
        self.cur = -1
        for name in list(self.painted):
            try:
                self.ctl.disable(name, priority=PRIORITY)
            except Exception:
                pass
        n, self.painted = len(self.painted), {}
        if n and hasattr(self.game, "update_lamps"):
            try:
                self.game.update_lamps()
            except Exception:
                pass
        log("light show \"%s\" over (%s) after %.1f s: %d lights back to the game" % (s.name, why, el, n))

    def tick(self):
        if getattr(self.game, "sound", None) is not self.snd:
            self.hook_sound()
            log("light shows: the game made a new sound player; its music is heard again")
        if self.cur < 0:
            return
        now = time.time()
        if now - self.last < 0.02:      # 50 frames a second, as the other makers' runtimes
            return
        self.last = now
        el = int((now - self.t0) * 1000)
        s = self.shows[self.cur]
        if el > 500:
            try:
                import pygame
                if not pygame.mixer.music.get_busy():
                    self.stop("its song ended")
                    return
            except Exception:
                pass
        if self.ls.done(s, el):
            self.stop("the show's steps ran out")
            return
        shown = []
        for k, name in self.leds:
            c = self.ls.show_colour(self.lights, s, k, el)
            if c is None:
                if name in self.painted:
                    del self.painted[name]
                    self.ctl.disable(name, priority=PRIORITY)
                continue
            hx = "%06x" % c
            if self.painted.get(name) != hx:
                self.ctl.enable(name, priority=PRIORITY, color=hx)
                self.painted[name] = hx
            shown.append("%s #%s" % (name, hx))
        if el // 1000 >= self.logged and self.logged < 3:
            self.logged += 1
            log("light show \"%s\" %d ms in: %s" % (s.name, el, ", ".join(shown[:3]) or "game's own"))


def make_lights(game, d):
    """The light-show player when the folder has a lights.show with shows, else None."""
    p, lp = os.path.join(d, "lights.show"), os.path.join(_HERE, "lightshow.py")
    if not os.path.isfile(p) or os.path.exists(os.path.join(d, "off")):
        return None
    try:
        ns = {"__name__": "lightshow", "__file__": lp}
        with open(lp) as f:
            exec(compile(f.read(), lp, "exec"), ns)

        class _LS(object):
            pass
        ls = _LS()
        ls.__dict__.update(ns)
        recs = {}
        lights, shows = ls.load(p, recs)
        log("light shows: %d from %s, %d lights" % (len(shows), p, len(lights)))
        for i, r in sorted(recs.items()):
            log("light pattern %d \"%s\": %s" % (i, r.name, "%d frames of %d lights" % (r.frames, r.lights) if r.px
                                                else "not loaded, its steps are dark"))
        if not shows or not lights:
            return None
        for s in shows:
            log("  show \"%s\" song %s%s" % (s.name, s.song or "(none)", ", looped" if s.loop else ""))
        pl = LightShows(game, ls, lights, shows)
        pl.resolve()
        if not pl.leds:
            return None
        pl.hook()
        return pl
    except Exception:
        log("light shows: off - %s" % traceback.format_exc())
        return None


def page_wanted():
    """Whether title.cfg asks for anything the settings page's mode does (its rows, the practice menu, co-op's
    result, spoken scores)."""
    # PAD-2130, PAD-2131, PAD-2132, PAD-2133, PAD-2134, PAD-2164, PAD-2138
    return bool(LEVELS["hc_on"] or LEVELS["df_on"] or COOP["on"] or COMP["on"] or SAVED["on"] or PRACTICE["on"]
                or IDLE["on"] or QUIET["on"] or SETTINGS["rows"] or snd_rows_on() or th_rows_on() or ac_any() or TYPES["items"] or TYPES["tables"] or CC.C.on)


def plays_alone():
    """Whether title.cfg asks for a play option that does something to the game itself, so it needs no custom mode:
    co-op, competition, the pause of the timers, a handicap on the game's own ball save (PAD-2745), practice of the
    game's own modes (PAD-2747)."""
    return bool(COOP["on"] or COMP["on"] or IDLE["on"] or LEVELS["hc_on"] and any(HC["save"])
                or PRACTICE["on"] and PRACTICE["own"])


def join(game, mode_dir=None):
    """Read the mode files and add PadRuntime to the game (once)."""
    if _state["made"]:
        return _state["runtime"]
    _state["made"] = True
    modes, title = load_modes(game, mode_dir or MODE_DIR)
    try:
        install_stock(game, load_stock(mode_dir or MODE_DIR))     # PAD-2155: the game's own modes, changed
    except Exception:
        log("the .stock files failed, the game's own modes run as they are: %s" % traceback.format_exc())
    load_levels(title, mode_dir or MODE_DIR)             # PAD-2130
    load_settings(title, modes)                          # PAD-2367: the modes' own rows
    load_access(title, mode_dir or MODE_DIR)             # PAD-2138: before any row's save writes back
    load_coop(title)                                     # PAD-2137
    load_cards(title)                                    # PAD-2496
    try:
        join_sounds(game, mode_dir or MODE_DIR)          # PAD-2134: music modes and sounds
    except Exception:
        log("sounds: off, the game's own play: %s" % traceback.format_exc())
    load_saved(title, modes)                             # PAD-2133
    load_comp(title)                                     # PAD-2131: after the rows its save writes back
    load_idle(title)                                     # PAD-2164
    load_quiet(title)                                    # PAD-2488
    load_captions(title, mode_dir or MODE_DIR, ("words", "place", "color") if unity_client(game) is not None else None)
    load_practice(title)                                 # PAD-2132
    load_types(title, modes, mode_dir or MODE_DIR)       # PAD-2367
    try:
        hook_leds(game)                                  # PAD-2138: the game's colours and ours
    except Exception:
        log("colour-blind inserts: off, the LEDs would not take it: %s" % traceback.format_exc())
    port = os.environ.get("PADMODES_PORT", "")
    tr = make_trace(title, mode_dir or MODE_DIR)
    fd = make_feed(mode_dir or MODE_DIR)                 # PAD-2101: the score feed, modes or none
    bd = make_boards(mode_dir or MODE_DIR)               # PAD-2293: the mode boards, with a feed or without
    at = load_attract(title, mode_dir or MODE_DIR)       # PAD-2136: the owner's pictures, clips and cards
    if bd is not None and bd.weeks is not None:
        at["items"] += bd.weeks.items()                  # PAD-2629: the week's mode, its leader, last week's winner
    _state["lights"] = make_lights(game, mode_dir or MODE_DIR)     # PAD-2139: shows need no PadRuntime
    rl = join_room(getattr(game, "sound", None), mode_dir or MODE_DIR)        # PAD-2529
    if CC.C.on:                                          # PAD-2489: modes or none
        try:
            _state["captions"] = make_captions(game)
        except Exception:
            log("captions: FAIL - %s" % traceback.format_exc())
    if not modes and not port and tr is None and fd is None and bd is None and rl is None and not at["items"] \
            and not plays_alone():                       # PAD-2745: PadRuntime plays these with no mode of ours
        if snd_rows_on() or th_rows_on() or ac_any() or CC.C.on:         # PAD-2489, PAD-2134, PAD-2138: a folder with only these has the page too
            try:
                _state["page"] = make_page(game)
            except Exception:
                log("settings page: FAIL - %s" % traceback.format_exc())
        return None
    rt = make_runtime(game, modes, title, port)
    _state["runtime"] = rt                    # SkeletonGame holds only a weakref
    known = sum(len(v) for v in getattr(game, "known_modes", {}).values())
    log("PadModes joined the game: %d custom mode(s); PadRuntime (AdvancedMode.Game, priority %d) "
        "beside %d game modes" % (len(modes), PRIORITY, known))
    if port:
        rt.write_port()
    join_chat(rt, game, fd)                              # PAD-2580
    if page_wanted():
        try:
            _state["page"] = make_page(game)
        except Exception:
            log("settings page: FAIL - %s" % traceback.format_exc())
    if at["items"]:                                      # PAD-2136
        try:
            _state["attract"] = make_attract(game, at)
        except Exception:
            log("attract items: FAIL - %s" % traceback.format_exc())
    if fd is not None and fd.path == "/scores":          # PAD-2466: the feed goes to the app, which may have photos
        try:
            _state["photos"] = make_photos(game, fd)
        except Exception:
            log("photos: FAIL - %s" % traceback.format_exc())
    return rt


# ============================================================================ the game's own modes: .stock
# PAD-2155: JJP's .stock files (PAD-1351) on a P-ROC game.  ``mode`` is one of the game's mode classes (the port
# report's game_modes).  ``points`` / ``points_x``: every award that mode makes through game.score becomes that
# many points / times that (the caller is found by the ``self`` of the frames that call game.score).
# ``shots_off``: switches that mode no longer hears (procgame's Mode.handle_event answers "not handled" for it, so
# the game's other modes still get them).  ``seconds`` and ``shots_add`` are JJP's only (the check refuses them).
MAX_STOCK = 32
_stock_state = {"on": False}


def load_stock(d):
    """[{file, mode, points, points_x, shots_off}] from the folder's ``*.stock``; [] when off."""
    if not os.path.isdir(d) or os.path.exists(os.path.join(d, "off")):
        return []
    out = []
    for fn in sorted(f for f in os.listdir(d) if f.endswith(".stock"))[:MAX_STOCK]:
        c = parse(_read(os.path.join(d, fn)))
        name = (c.get("mode") or "").strip()
        if not name:
            log("%s: no mode = line, left out" % fn)
            continue
        try:
            x = float((c.get("points_x") or "1").strip())
        except ValueError:
            x = 1.0
        out.append({"file": fn, "mode": name, "points": to_int(c.get("points"), 0), "points_x": x,
                    "shots_off": set((c.get("shots_off") or "").replace(",", " ").split())})
        log("STOCK %s: %s%s%s%s" % (fn, name, ", points %d" % out[-1]["points"] if out[-1]["points"] else "",
                                    ", points x%g" % x if x != 1 else "",
                                    ", shots off %s" % " ".join(sorted(out[-1]["shots_off"]))
                                    if out[-1]["shots_off"] else ""))
    return out


def _mode_base():
    pg = sys.modules.get("procgame.game")
    return getattr(pg, "Mode", None)


def _award_mode(frame, base, depth=10):
    """The procgame Mode whose code made this game.score call (the first frame whose self is a Mode)."""
    f = frame
    for _ in range(depth):
        if f is None:
            return None
        me = f.f_locals.get("self")
        if me is not None and base is not None and isinstance(me, base):
            return me
        f = f.f_back
    return None


def _event_switch(game, event):
    try:
        v = event.get("value") if isinstance(event, dict) else getattr(event, "value", None)
        if v is None:
            return None
        try:
            return game.switches[v].name
        except Exception:
            return _by_number(game, str(v))
    except Exception:
        return None


def install_stock(game, stock, base=None, score_on=None, entry=None):
    """The .stock files on the running game: a listed mode's points changed in the score call its code makes, and its
    shots_off switches kept from its handle_event.  *base*: the game's Mode class (procgame's unless given; Dutch
    Pinball's dp.mode.Mode).  *score_on*: (object, name) of the score call (game.score unless given; a class, such as
    dp.main.Main, has the call wrapped for every instance).  *entry*: (points_of, with_points) when that call carries
    an entry and not a number (dp's ScoringEntry): the points read from it, and a new entry with the new points."""
    if not stock or _stock_state["on"]:
        return
    _stock_state["on"] = True
    base = base if base is not None else _mode_base()
    by_cls = dict((s["mode"], s) for s in stock)
    if any(s["points"] or s["points_x"] != 1 for s in stock):
        target, attr = score_on or (game, "score")
        orig_score = getattr(target, attr)
        at = 1 if isinstance(target, type) else 0       # a class's call: self comes first
        points_of, with_points = entry or (lambda v: v, lambda v, n: n)

        def score(*a, **k):
            try:
                me = _award_mode(sys._getframe(1), base)
                s = by_cls.get(type(me).__name__) if me is not None else None
                if s is not None and len(a) > at:
                    points = points_of(a[at])
                    if not isinstance(points, bool) and isinstance(points, (int, float)) and points:
                        new = s["points"] if s["points"] else int(round(points * s["points_x"]))
                        if new != points:
                            log("STOCK %s: award %d (the game's %d)" % (s["mode"], new, points))
                            a = a[:at] + (with_points(a[at], new),) + a[at + 1:]
            except Exception:
                pass
            return orig_score(*a, **k)

        setattr(target, attr, score)
    off = dict((s["mode"], s["shots_off"]) for s in stock if s["shots_off"])
    if off and base is not None:
        orig_event = base.handle_event

        def handle_event(self, event, *a, **k):
            names = off.get(type(self).__name__)
            if names:
                sw = _event_switch(game, event)
                if sw in names:
                    log("STOCK %s: %s goes by it" % (type(self).__name__, sw))
                    return False
            return orig_event(self, event, *a, **k)

        base.handle_event = handle_event
    elif off:
        log("STOCK: no procgame Mode class to hold shots_off back")
    log("%d .stock file(s): %s" % (len(stock), ", ".join(s["mode"] for s in stock)))

# ============================================================================ handicap and difficulty (PAD-2130)
# tools/jjp_emu/mkjjpmodes.py level_scale is the reference; every runtime works it out the same way.
HC_PLAYERS = 4
HC_TIME = (70, 80, 90, 100, 110, 120, 130)               # -3 .. +3
HC = {"time": HC_TIME, "save": (0,) * 7}                 # PAD-2496: title.cfg handicap_levels, handicap_ball_save
DF_KEYS = ("very_easy", "easy", "medium", "hard", "extra_hard")
DF_NAMES = ("Very Easy", "Easy", "Medium", "Hard", "Extra Hard")
DF_TIME = (125, 110, 100, 90, 75)                         # Stern's DIFF_TIMER_PCT
DF_MEDIUM = 2
PAGE_HOLD = 5.0                 # both flipper buttons held this long in attract open the page
PAGE_IDLE = 20.0                # no press for this long saves and closes it
SETTINGS_FILE = "pad_settings.cfg"
LEVELS = {"hc_on": False, "df_on": False, "hc": [0] * HC_PLAYERS, "df": DF_MEDIUM,
          "hc0": [0] * HC_PLAYERS, "df0": DF_MEDIUM, "path": None}


def parse_handicap(v):
    """title.cfg handicap = on | off | <p1> [p2 p3 p4] -> (on, [four levels]), or None when it cannot be read."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return False, [0] * HC_PLAYERS
    if w in ("on", "yes"):
        return True, [0] * HC_PLAYERS
    got = [x for x in re.split(r"[\s,]+", w) if x]
    if len(got) > HC_PLAYERS or not all(re.match(r"^[-+]?\d+$", x) for x in got):
        return None
    lv = [int(x) for x in got]
    if any(x < -3 or x > 3 for x in lv):
        return None
    return True, lv + [0] * (HC_PLAYERS - len(lv))


def parse_difficulty(v):
    """title.cfg difficulty = on | off | very_easy ... extra_hard -> (on, index), or None."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return False, DF_MEDIUM
    if w in ("on", "yes"):
        return True, DF_MEDIUM
    for i, (k, n) in enumerate(zip(DF_KEYS, DF_NAMES)):
        if w in (k, n.lower()):
            return True, i
    return None


def parse_six(v, lo, hi, zero):
    """PAD-2496: six numbers, for -3 -2 -1 +1 +2 +3 -> seven numbers with *zero* for level 0; None when unreadable."""
    got = str(v or "").replace(",", " ").split()
    try:
        n = [int(x) for x in got]
    except ValueError:
        return None
    if len(n) != 6 or min(n) < lo or max(n) > hi:
        return None
    return tuple(n[:3] + [zero] + n[3:])


def load_shares(title):
    """PAD-2496: the time shares and the ball save changes title.cfg gives the handicap levels."""
    HC.update(time=HC_TIME, save=(0,) * 7)
    v = str(title.get("handicap_levels", "") or "").strip()
    if v:
        got = parse_six(v, 25, 175, 100)
        if got is None:
            log("title.cfg handicap_levels = %s: want six percentages, 25 to 175; the usual ones" % v)
        HC["time"] = got or HC_TIME
    v = str(title.get("handicap_ball_save", "") or "").strip().lower()
    if v not in ("", "off", "no"):
        got = parse_six(v, -30, 60, 0)
        if got is None:
            log("title.cfg handicap_ball_save = %s: want six numbers of seconds, -30 to 60; none" % v)
        HC["save"] = got or (0,) * 7


def level_scale(n, h=0, d=DF_MEDIUM, count=False):
    """n seconds (or, with count, a count of shots) at handicap h and difficulty d; 0 stays 0, never below 1."""
    if n <= 0:
        return n
    th, td = HC["time"][h + 3], DF_TIME[d]
    if count:
        th, td = 200 - th, 200 - td
    return max(1, (n * th * td + 5000) // 10000)


def level_of(p):
    """(handicap, difficulty) for player index p (0 = player 1)."""
    if COMP["game"]:                                     # PAD-2131: a competition game: no handicap, Normal
        return 0, DF_MEDIUM
    h = LEVELS["hc"][p] if LEVELS["hc_on"] and 0 <= p < HC_PLAYERS else 0
    if Names.on is not None:                             # PAD-2690: the level that came with the player's name goes first
        h = Names.on.level(p) or h
    return h, (LEVELS["df"] if LEVELS["df_on"] else DF_MEDIUM)


def settings_path(mode_dir):
    """Beside the game's own settings (config/), so it lasts as long as they do."""
    game_dir = os.path.dirname(os.path.dirname(os.path.abspath(mode_dir)))
    cfg = os.path.join(game_dir, "config")
    return os.path.join(cfg if os.path.isdir(cfg) else game_dir, SETTINGS_FILE)


def load_levels(title, mode_dir):
    """The levels title.cfg asks for, then the operator's saved choices over them."""
    load_shares(title)
    hc = parse_handicap(title.get("handicap", ""))
    if hc is None:
        log("title.cfg handicap = %s: not -3 to 3 for up to 4 players; no handicap" % title.get("handicap"))
        hc = (False, [0] * HC_PLAYERS)
    df = parse_difficulty(title.get("difficulty", ""))
    if df is None:
        log("title.cfg difficulty = %s: not a difficulty; no difficulty" % title.get("difficulty"))
        df = (False, DF_MEDIUM)
    LEVELS.update(hc_on=hc[0], hc=list(hc[1]), hc0=list(hc[1]), df_on=df[0], df=df[1], df0=df[1],
                  path=settings_path(mode_dir))
    if not (hc[0] or df[0]):
        return
    got = {}
    if os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            log("settings: %s cannot be read; title.cfg's levels" % LEVELS["path"])
    for p in range(HC_PLAYERS):
        v = to_int(got.get("hcap%d" % (p + 1)), 99)
        if -3 <= v <= 3:
            LEVELS["hc"][p] = v
    if got.get("difficulty") in DF_KEYS:
        LEVELS["df"] = DF_KEYS.index(got["difficulty"])
    log("handicap %s, difficulty %s (title.cfg, then %s)" % (
        " ".join("%+d" % x for x in LEVELS["hc"]) if hc[0] else "off",
        DF_NAMES[LEVELS["df"]] if df[0] else "off", LEVELS["path"] if got else "nothing saved"))


def save_levels():
    text = "# PAD custom mode settings, changed on the machine (PAD-2130)\n"
    if LEVELS["hc_on"]:
        text += "".join("hcap%d = %d\n" % (p + 1, LEVELS["hc"][p]) for p in range(HC_PLAYERS))
    if LEVELS["df_on"]:
        text += "difficulty = %s\n" % DF_KEYS[LEVELS["df"]]
    if COOP["on"]:
        text += "coop = %s\n" % CO_KEYS[COOP["style"]]              # PAD-2137
    if COMP["on"]:
        text += "competition = %s\n" % ("on" if COMP["row"] else "off")   # PAD-2131
    if IDLE["on"]:
        text += "idle_pause = %s\n" % ("on" if IDLE["row"] else "off")   # PAD-2164
    if QUIET["on"]:
        text += "quiet_hours = %s\n" % ("on" if QUIET["row"] else "off")   # PAD-2488
    text += CC.C.text()                                              # PAD-2489
    text += sound_settings_text()                                    # PAD-2134
    if th_rows_on():
        text += theme_settings_text()                                # PAD-2497
    if SAVED["on"]:
        text += "saved_progress = %s\n" % SV_KEYS[SAVED["row"]]      # PAD-2133
    if PRACTICE["on"]:                                               # PAD-2132
        text += "practice = %s\nprsave = %d\nprquit = %d\n" % (
            "on" if PRACTICE["en"] else "off", PRACTICE["save"], PRACTICE["quit"])
    text += access_settings_text()                                   # PAD-2138
    text += "".join("set.%s = %d\n" % (r["id"], r["idx"]) for r in SETTINGS["rows"])      # PAD-2367
    tmp = LEVELS["path"] + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.rename(tmp, LEVELS["path"])


def page_rows():
    """[(label, [value texts], index of the value now, setter)] of the page."""
    rows = []
    if LEVELS["hc_on"]:
        for p in range(HC_PLAYERS):
            def put(i, p=p):
                LEVELS["hc"][p] = i - 3
            rows.append(("Player %d Handicap" % (p + 1), ["%+d" % x if x else "0" for x in range(-3, 4)],
                         LEVELS["hc"][p] + 3, put))
    if LEVELS["df_on"]:
        def put_d(i):
            LEVELS["df"] = i
        rows.append(("Custom Mode Difficulty", list(DF_NAMES), LEVELS["df"], put_d))
    if COOP["on"]:                                                    # PAD-2137
        def put_c(i):
            COOP["style"] = i
        rows.append((CO_ROW, list(CO_NAMES), COOP["style"], put_c))
    if COMP["on"]:                                                    # PAD-2131
        def put_p(i):
            COMP["row"] = i
        rows.append((CP_ROW, list(CP_NAMES), COMP["row"], put_p))
    if IDLE["on"]:                                                    # PAD-2164
        def put_i(i):
            IDLE["row"] = i
        rows.append((IP_ROW, list(IP_NAMES), IDLE["row"], put_i))
    if QUIET["on"]:                                                   # PAD-2488
        def put_q(i):
            QUIET["row"] = i
        rows.append((QH_ROW, list(QH_NAMES), QUIET["row"], put_q))
    rows += CC.C.rows()                                               # PAD-2489
    if SAVED["on"]:                                                   # PAD-2133
        def put_s(i):
            SAVED["row"] = i
        rows.append((SV_ROW, list(SV_NAMES), SAVED["row"], put_s))
    if PRACTICE["on"]:                                                # PAD-2132
        def put_pe(i):
            PRACTICE["en"] = i
        def put_ps(i):
            PRACTICE["save"] = PR_SAVES[i]
        def put_pq(i):
            PRACTICE["quit"] = PR_QUITS[i]
        rows.append(("Practice Mode", ["Off", "On"], PRACTICE["en"], put_pe))
        rows.append(("Practice Ball Save", pr_secs(PR_SAVES), PR_SAVES.index(PRACTICE["save"]), put_ps))
        rows.append(("Practice Auto Quit", pr_secs(PR_QUITS), PR_QUITS.index(PRACTICE["quit"]), put_pq))
    return rows + setting_rows() + access_rows() + theme_rows() + sound_rows()       # PAD-2497, PAD-2367, PAD-2138, PAD-2134


# ============================================================================ the modes' own rows (PAD-2367)
# A mode's `setting = key | Label | values | default | help` lines (JJP's operator menu rows, PAD-2019) are rows of the
# settings page here.  Blocks read them with the setting value.  Saved as "set.<mode file>.<key> = <place>"; a line of
# title.cfg is one row every mode shares.
SETTINGS = {"rows": []}


def parse_setting(line):
    """One setting line -> its row, or None when it cannot be read (mkjjpmodes.parse_setting is the check's)."""
    import re
    f = [x.strip() for x in line.split("|", 4)]
    if len(f) < 3 or not all(f[:3]):
        return None
    r = re.match(r"^(-?\d+)\s*-\s*(-?\d+)(?:\s+by\s+(\d+))?$", f[2])
    if r:
        a, z, st = int(r.group(1)), int(r.group(2)), max(1, int(r.group(3) or 1))
        names = [str(n) for n in range(a, min(z, a + 63 * st) + 1, st)]
    else:
        names = [x.strip() for x in f[2].split(",") if x.strip()][:64]
    if not names:
        return None
    low, d = [n.lower() for n in names], (f[3].lower() if len(f) > 3 else "")
    return {"key": f[0], "label": f[1], "values": names, "idx": low.index(d) if d in low else 0,
            "help": f[4] if len(f) > 4 else "", "numeric": bool(r)}


def load_settings(title, modes):
    """Every mode's rows, with the operator's saved choices over their defaults."""
    del SETTINGS["rows"][:]
    shared, by_id, got = set(_lines(title, "setting")), {}, {}
    if any(m["cfg"].get("setting") for m in modes) and LEVELS.get("path") and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            log("settings: %s cannot be read; the modes' own defaults" % LEVELS["path"])
    for m in modes:
        m["settings"] = {}
        for ln in _lines(m["cfg"], "setting"):
            row = parse_setting(ln)
            if row is None:
                log("%s: setting %s: cannot be read; skipped" % (m["file"], ln))
                continue
            row["id"] = "%s.%s" % ("title" if ln in shared else m["file"][:-5], row["key"])
            if row["id"] not in by_id:
                v = to_int(got.get("set." + row["id"]), -1)
                if 0 <= v < len(row["values"]):
                    row["idx"] = v
                by_id[row["id"]] = row
                SETTINGS["rows"].append(row)
                log("setting %s: %s = %s" % (row["id"], row["label"], row["values"][row["idx"]]))
            m["settings"][row["key"]] = by_id[row["id"]]


def setting_value(m, key):
    """What a mode reads: a number row's number, else the choice's place (0: the first)."""
    r = (m.get("settings") or {}).get(key)
    if r is None:
        return 0
    return int(r["values"][r["idx"]]) if r["numeric"] else r["idx"]


def setting_rows():
    out = []
    for r in SETTINGS["rows"]:
        def put(i, r=r):
            r["idx"] = i
        out.append((r["label"], list(r["values"]), r["idx"], put))
    return out


def setting_help(label):
    """The help line of the modes' row *label*, or ""."""
    for r in SETTINGS["rows"]:
        if r["label"] == label:
            return r["help"]
    return ""


# ============================================================================ practice mode (PAD-2132)
# tools/spooky_emu/modes/unity/PadModes.cs `Practice` and tools/jjp_emu/jjpmodes.c are the references.  title.cfg
# `practice = on`.  In attract, both flipper buttons held 1.5 s open a menu of our modes (NORMAL GAME first); the
# flippers pick, Start plays the pick.  A practice game starts the pick at each ball start and the ball is the
# player's last, with the Practice Ball Save on it.  1.5 s after the mode ends, or when no flipper is pressed for
# Practice Auto Quit seconds, the flippers go off and the ball drains, which ends the game.  The score feed posts
# nothing of it, and 4 s after it the menu is back on the same pick.  Held on to 5 s, the settings page opens instead.
# After ours the menu lists the game's own modes (PAD-2747: title.cfg's practice_game lines, padown_proc.py).  One of
# those starts when the ball reaches the playfield, or PR_OWN_LANE seconds after the ball's start.
PR_OWN_LANE = 30.0
PR_OWN_INTRO = 40.0          # the longest the auto quit waits while the game holds the flippers off for an intro
PR_SAVES = tuple(range(0, 61, 5))
PR_QUITS = tuple(range(0, 121, 5))
PR_HOLD, PR_IDLE, PR_END_QUIET, PR_START_WAIT, PR_AGAIN = 1.5, 30.0, 1.5, 5.0, 4.0
PRACTICE = {"on": False, "en": 1, "save": 0, "quit": 15,
            "open": False, "menu": None, "title": {}, "idle": 30.0, "left": 0,      # PAD-2372
            "armed": None, "game": None, "again": None, "again_at": 0.0,
            "old_balls": None, "ball_at": 0.0, "flip_at": 0.0, "end_at": 0.0, "started": False, "flip_off": False,
            "own": [], "own_at": 0.0}


def pr_secs(steps):
    return ["Off" if x == 0 else "%d s" % x for x in steps]


def pr_step(s, steps, default):
    s = (s or "").strip()
    if not s.isdigit():
        return default
    v = int(s)
    return min(steps, key=lambda x: abs(x - v))


def pr_picks(modes):
    """The modes the menu offers: every one that is not a start-hold challenge."""
    return [m for m in modes if (m["cfg"].get("start_hold") or "no").strip().lower() != "yes"]


def pr_label(m):
    return (m.get("title") or m["name"]).upper()


class PracticeMenu(object):
    """PAD-2372: the practice menu laid out as title.cfg's practice_row lines say: folders, order, names, what is left
    off.  pinball_decryptor/core/practice_layout.py is the reference; tools/jjp_emu/padlayout.h is the walk in C."""
    KINDS = ("folder", "mode", "type", "game", "games")

    def __init__(self, title="PRACTICE", normal="NORMAL GAME"):
        self.title, self.normal, self.rows, self.items, self.open, self.sel = title, normal, [], [], -1, 0

    def add_row(self, v):
        """``<depth> [hide] <kind> [id] [| name]``: True when it is a row."""
        left, _bar, name = v.partition("|")
        w = left.split()
        if len(self.rows) >= 128 or len(w) < 2 or w[0] not in "01234" or len(w[0]) != 1:
            return False
        depth, hide = int(w.pop(0)), w[0].lower() == "hide"
        w = w[1:] if hide else w
        kind = w[0].lower() if w else ""
        ident = " ".join(w[1:])
        if kind not in self.KINDS or not (ident or kind in ("folder", "games")):
            return False
        self.rows.append((depth, hide, kind, ident, name.strip()[:31]))
        return True

    def build(self, cands):
        """*cands*: ``[(kind, what it starts, id, label)]`` in the order they show with no rows."""
        used, of_row = set(), {}
        for n, (_d, _h, kind, ident, _name) in enumerate(self.rows):    # a mode a row names is that row's
            for c, x in enumerate(cands):
                if c not in used and x[0] == kind and x[2].lower() == ident.lower():
                    used.add(c)
                    of_row[n] = c
                    break
        got, at, can = [], {}, 0

        def add(c, label, parent):
            used.add(c)
            got.append({"kind": cands[c][0], "ref": cands[c][1], "label": label, "parent": parent, "shown": True})
        for n, (depth, hide, kind, _ident, name) in enumerate(self.rows):
            if hide:
                if kind == "games":
                    used.update(c for c, x in enumerate(cands) if x[0] == "game")
                continue
            if kind not in ("folder", "games") and n not in of_row:
                continue                                                # its mode is not on this machine
            depth = min(depth, can)
            parent = at[depth - 1] if depth else -1
            can = depth
            if kind == "folder":
                at[depth] = len(got)
                can = min(depth + 1, 4)
                got.append({"kind": kind, "ref": None, "label": name or "FOLDER", "parent": parent, "shown": False})
            elif kind == "games":
                for c, x in enumerate(cands):
                    if x[0] == "game" and c not in used:
                        add(c, x[3], parent)
            else:
                add(of_row[n], name or cands[of_row[n]][3], parent)
        for c, x in enumerate(cands):
            if c not in used:
                add(c, x[3], -1)
        for i in reversed(got):
            if i["shown"] and i["parent"] >= 0:
                got[i["parent"]]["shown"] = True
        place, self.items = {}, []
        for n, i in enumerate(got):
            if i["shown"]:
                place[n] = len(self.items)
                i["parent"] = place.get(i["parent"], -1)
                self.items.append(i)
        self.open, self.sel = -1, 0

    def page(self):
        return [n for n, i in enumerate(self.items) if i["parent"] == self.open]

    def here(self):
        p = self.page()
        return self.items[p[self.sel - 1]] if 0 < self.sel <= len(p) else None

    def count(self):
        return len(self.page()) + 1

    def folders(self):
        return any(i["kind"] == "folder" for i in self.items)

    def heading(self):
        return self.title if self.open < 0 else self.items[self.open]["label"]

    def label(self, line):
        p = self.page()
        if not 0 < line <= len(p):
            return self.normal if self.open < 0 else "< BACK"
        i = self.items[p[line - 1]]
        return i["label"] + (" >" if i["kind"] == "folder" else "")

    def move(self, step):
        self.sel = (self.sel + step) % self.count()

    def both(self):
        """Both flippers: into a folder, or back out of one."""
        h = self.here()
        if h is not None and h["kind"] == "folder":
            self.open, self.sel = self.page()[self.sel - 1], 1
        elif self.open >= 0:
            was, self.open = self.open, self.items[self.open]["parent"]
            self.sel = self.page().index(was) + 1

    def pick(self):
        """What Start plays, or None for a normal game."""
        h = self.here()
        return h["ref"] if h is not None and h["kind"] != "folder" else None

    def chosen(self):
        """:meth:`pick` with its kind: ("mode" or "type", the mode), or ("", None) for a normal game."""
        h = self.here()
        return (h["kind"], h["ref"]) if h is not None and h["kind"] != "folder" else ("", None)

    def go_to(self, what, kind=""):
        self.open, self.sel = -1, 0
        for n, i in enumerate(self.items):
            if i["kind"] != "folder" and kind in ("", i["kind"]) and i["ref"] is what:
                self.open = i["parent"]
                self.sel = self.page().index(n) + 1
                return


# ============================================================================ game types and score tables (PAD-2367)
# A mode with a game_type line is a line of its own on the menu practice mode uses.  A game started on it starts the mode
# on each player's first ball; with game_over = yes that ball is the player's last, as in a practice game, but its scores
# count.  score_table keeps the best mode totals of those games in a file beside the settings, takes a new place's
# initials after the game, and shows the table in attract.  A mode with a score_table and no game_type keeps the best
# runs of every game but a practice game (PAD-2491).
GT_MAX = 9
ST_IDLE = 20.0                  # no press for this long: the initials are taken as they are
ST_FIRST = 15.0                 # the first table, this long into attract, and at most this long between two tables
ST_REPEAT, ST_RUN = 0.6, 0.12   # a flipper held this long runs through the letters, one each ST_RUN
ST_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 <"      # < takes the last letter back
TYPES = {"items": [], "title": {}, "look": {}, "game": None, "over": False, "had": set(), "tables": [], "best": {},
         "new": [], "pics": {}, "dir": ""}      # best: {(mode file, player): total}; new: a player's places, made and not entered


def gt_text(key, stock=""):
    return (TYPES["title"].get(key) or "").strip() or stock


def load_types(title, modes, d):
    """The modes' game_type and score_table lines (after load_levels, which knows where the settings are)."""
    TYPES.update(items=[], title=title, look={}, game=None, over=False, had=set(), tables=[], best={}, new=[], pics={},
                 dir=d)
    for m in modes:
        c = m["cfg"]
        if (c.get("game_type") or "").strip():
            if len(TYPES["items"]) >= GT_MAX:
                continue
            TYPES["items"].append(m)
        places = min(10, to_int(c.get("score_table"), 0))
        if places <= 0:
            continue
        path = os.path.join(os.path.dirname(LEVELS["path"] or settings_path(d)),
                            "pad_scores_%s.txt" % os.path.splitext(m["file"])[0])
        t = {"m": m, "places": places, "rows": [], "lit": -1, "every": max(5, to_int(c.get("score_table_every"), 45)),
             "secs": max(2, to_int(c.get("score_table_seconds"), 8)), "next": 0.0, "path": path}
        if os.path.isfile(path):
            try:
                t["rows"] = st_parse(_read(path), places)
            except Exception:
                log("score table: %s cannot be read; it starts empty" % path)
        TYPES["tables"].append(t)
    if not TYPES["items"]:
        if TYPES["tables"]:
            log("score tables: %d, of the modes' best runs in any game" % len(TYPES["tables"]))
        return
    look = {"panel_color": gt_text("game_type_panel_color", "000000e0"), "title_color": gt_text("game_type_title_color", "ffdc00"),
            "value_color": gt_text("game_type_pick_color", "ffffff"), "timer_color": gt_text("game_type_hint_color", "c8c8c8")}
    for k, v in (("panel_at", "game_type_at"), ("title_at", "game_type_title_at"), ("value_at", "game_type_lines_at"),
                 ("timer_at", "game_type_hint_at"), ("font_title", "game_type_font_title"),
                 ("font_value", "game_type_font_item"), ("font_timer", "game_type_font_hint")):
        look[k] = gt_text(v)
    TYPES["look"] = look
    log("game types: %d on the menu, %d with a score table" % (len(TYPES["items"]), len(TYPES["tables"])))


def st_counts(m):
    """Whether a run of the mode counts for its table in this game: a game type's in its own game only (PAD-2491)."""
    if (m["cfg"].get("game_type") or "").strip():
        return m is TYPES["game"]
    return PRACTICE["game"] is None and to_int(m["cfg"].get("score_table"), 0) > 0


def st_places(best):
    """{(mode file, player): total} -> [{"p": player, "at": [(table, total, place)]}]: the places left once all the
    players' totals are in, a player's best place first, so each player is asked for the initials once (PAD-2491)."""
    out = {}
    for t in TYPES["tables"]:
        rows = [list(x) for x in t["rows"]]
        for f, p in sorted(k for k in best if k[0] == t["m"]["file"]):
            st_put(rows, best[f, p], (p,), t["places"])
        for i, (n, who) in enumerate(rows):
            if isinstance(who, tuple):
                out.setdefault(who[0], []).append((t, n, i))
    return [{"p": p, "at": sorted(out[p], key=lambda x: x[2])} for p in sorted(out)]


def st_put(rows, total, who, places):
    """A total into the rows; the older of two equal ones stays above -> its place from 0, or -1."""
    i = 0
    while i < len(rows) and rows[i][0] >= total:
        i += 1
    if total <= 0 or i >= places:
        return -1
    rows.insert(i, [total, who])
    del rows[places:]
    return i


def st_parse(text, places):
    """"<total> <initials>" a line -> [[total, initials]], best first."""
    out = []
    for s in text.splitlines():
        n, _sp, who = s.strip().partition(" ")
        if n.isdigit():
            st_put(out, int(n), who.strip()[:3], places)
    return out


def st_save(t):
    try:
        tmp = t["path"] + ".tmp"
        with open(tmp, "w") as f:
            f.write("# PAD score table of %s: a total and its initials a line, best first\n" % t["m"]["name"])
            for n, who in t["rows"]:
                f.write("%d %s\n" % (n, who))
        getattr(os, "replace", os.rename)(tmp, t["path"])
        log("score table: saved to %s" % t["path"])
    except Exception as e:
        log("score table: NOT saved (%s)" % e)


def st_title(t):
    c = t["m"]["cfg"]
    return (c.get("score_table_title") or "").strip() or t["m"]["name"].upper() + " HIGH SCORES"


def st_look(t):
    """A table's panel as a mode's panel keys: its place, its colours and its fonts."""
    c = t["m"]["cfg"]
    return {"panel_at": (c.get("score_table_at") or "").strip() or "20 8 60 84",
            "panel_color": c.get("score_table_panel_color") or "000000c8",
            "title_color": c.get("score_table_title_color") or c.get("title_color") or "ffffff",
            "value_color": c.get("score_table_line_color") or c.get("value_color") or "ffdc00",
            "font_title": c.get("score_table_font_title") or c.get("font_title") or "",
            "font_value": c.get("score_table_font_line") or c.get("font_value") or ""}


def st_attract_off():
    """title.cfg attract_champions = off: a table shows only when a place was just made."""
    return gt_text("attract_champions", "on").lower() in ("off", "no")


def pr_active():
    return PRACTICE["on"] and PRACTICE["en"]


def ty_open():
    """The game types on offer: one whose mode waits for its week (PAD-2629) is not."""
    return [m for m in TYPES["items"] if not week_hold(m["name"])]


def pr_lay_out(modes):
    """The menu's lines: a normal game, the game types (PAD-2367), then practice on each mode, laid out as title.cfg says."""
    P, title, ty = PRACTICE, PRACTICE["title"], ty_open()
    if P["menu"] is None:
        P["menu"] = PracticeMenu((title.get("practice_title") or "").strip() or (gt_text("game_type_title", "GAME TYPE") if ty else "PRACTICE"),
                                 (title.get("practice_normal") or "").strip() or (gt_text("game_type_normal", "NORMAL GAME") if ty else "NORMAL GAME"))
        for row in (title.get("practice_row") or "").split("\n"):
            if row.strip() and not P["menu"].add_row(row):
                log("title.cfg: practice_row = %s: not used" % row)
        s = (title.get("practice_count") or "").strip()
        P["idle"] = min(120, max(10, int(s))) if s.isdigit() else PR_IDLE
    cands = [("type", m, m["cfg"]["game_type"].strip(), m["cfg"]["game_type"].strip()) for m in ty]
    if pr_active():
        cands += [("mode", m, os.path.splitext(m["file"])[0], ("PRACTICE: " if ty else "") + pr_label(m))
                  for m in pr_picks(modes)]
        ours = set(pr_label(m)[:31] for m in pr_picks(modes))
        cands += [("game", m, m["name"], ("PRACTICE: " if ty else "") + m["name"]) for m in P["own"] if m["name"] not in ours]
    P["menu"].build(cands)
    return P["menu"]


def pr_plays():
    """The mode whose end ends the ball: the practice game's, or a game type's with game_over = yes."""
    return TYPES["game"] if TYPES["over"] else PRACTICE["game"]


def table_layer(game, t, lit):
    """A score table: its title in the top of its panel, a row a place under it."""
    dmd = AV.dmd_of(game)
    look = st_look(t)
    W, H = _display_size(game)
    x0, y0, w, h = [int(a * b / 100.0) for a, b in zip(place(look, "panel_at"), (W, H, W, H))]
    w, h = max(8, w), max(8, h)
    frame = dmd.Frame(w, h)
    frame.fill_rect(0, 0, w, h, colour(look["panel_color"], (0, 0, 0, 200)))
    f = _font(game, look["font_title"])
    if f is not None:
        size, (tw, th) = _fit(f, st_title(t), int(w * 0.92), max(10, int(h * 0.14)), max(1, int(h * 0.14)))
        f.draw(frame, st_title(t), int((w - tw) / 2), int(h * 0.03 + (h * 0.14 - th) / 2), colour(look["title_color"])[:3],
               None, font_size=size)
    f = _font(game, look["font_value"])
    row = h * 0.76 / t["places"]
    cells = [("%d." % (i + 1), who, commas(n)) for i, (n, who) in enumerate(t["rows"])]
    if f is not None:
        size = max(6, int(min(row * 0.68, h * 0.12, w * 0.055)))
        for c in cells:
            for text, part in zip(c, (0.12, 0.28, 0.44)):
                if text:
                    size = min(size, _fit(f, text, int(w * part), size)[0])
        for i, c in enumerate(cells):
            col = colour(look["value_color"])[:3]
            if i == lit:
                col = (255, 255, 255) if tuple(col) != (255, 255, 255) else (255, 220, 0)
            for k, text in enumerate(c):
                if not text:
                    continue
                _s, (tw, th) = _fit(f, text, w, size)
                x = w * (0.05, 0.20, 0.95)[k] - (tw if k == 2 else 0)
                f.draw(frame, text, int(x), int(h * 0.20 + row * i + (row - th) / 2), col, None, font_size=size)
    layer = dmd.FrameLayer(opaque=False, frame=frame)
    layer.set_target_position(x0, y0)
    return layer


def load_practice(title):
    """title.cfg practice = on, then the operator's saved Practice rows (after load_levels)."""
    on = (title.get("practice") or "off").strip().lower() in ("on", "yes")
    PRACTICE.update(on=on, en=1, save=0, quit=15, open=False, menu=None, title=title, armed=None,
                    game=None, again=None, again_at=0.0,
                    old_balls=None, ball_at=0.0, end_at=0.0, started=False, flip_off=False,
                    own=OWN.load(title) if on else [], own_at=0.0)
    if not on:
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    if got.get("practice"):
        PRACTICE["en"] = 0 if got["practice"].strip().lower() == "off" else 1
    PRACTICE["save"] = pr_step(got.get("prsave"), PR_SAVES, 0)
    PRACTICE["quit"] = pr_step(got.get("prquit"), PR_QUITS, 15)
    log("practice: Practice Mode %s on the settings page (ball save %d s, auto quit %d s)" % (
        "On" if PRACTICE["en"] else "Off", PRACTICE["save"], PRACTICE["quit"]))


# ============================================================================ accessibility (PAD-2138)
# title.cfg `colour_blind = red_green|blue_yellow` puts a Color Blind row (Off, Red-Green, Blue-Yellow) on the
# settings page, on the title's choice to start; `spoken_scores = on` puts a Spoken Scores row (Off, On), Off by
# default.  pad_settings.cfg keeps `colour_blind = <key>` and `spoken_scores = on|off`.  The colours are remapped
# where every one reaches the machine: the LED driver's color, fade_to_color and color_with_fade (procgame/game/pdb),
# so the game's own inserts and shows and ours all change.  The remap is Stern's (core/accessibility.py remap).  The
# words are the build's speak/speak_NN_word.wav files: "player p <score>" at each ball's end, and every player's
# score when the left flipper button alone is held 2 s in attract.
AC_CVD_KEYS = ("off", "red_green", "blue_yellow")
AC_CVD_NAMES = ("Off", "Red-Green", "Blue-Yellow")
AC_CVD_ROW = "Color Blind"
AC_SP_ROW = "Spoken Scores"
AC_MAP = (((0, -50), (250, 1050), (500, 1550), (1200, 1900), (1800, 2100), (2400, 2600), (2750, 3350), (3000, 3400),
           (3600, 3550)),
          ((0, 0), (250, 250), (500, 400), (1200, 1350), (1800, 2000), (2400, 2300), (2750, 2900), (3000, 3050),
           (3600, 3600)))
AC_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
            "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
            "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion",
            "player", "points")
AC_HOLD, AC_GAP, AC_AGAIN = 2.0, 0.04, 30.0
ACCESS = {"cvd_on": False, "cvd": 0, "sp_on": False, "sp": 0, "dir": "", "depth": 0, "hooked": False,
          "count": 0, "seen": set(), "said": 0, "said_at": 0.0, "said_n": -1, "said_p": -1,
          "q": [], "n": 0, "busy_to": 0.0, "snd": {}, "end": None, "last": None, "hold_t0": None, "hold_said": False,
          "volume": None}       # a call that gives the speech's volume 0-1 (PAD-2357: Dutch Pinball's voice volume)


def ac_any():
    return ACCESS["cvd_on"] or ACCESS["sp_on"]


# title.cfg `lamp_colours = red ff8800, blue 00ff40` (PAD-2635): the game's nine colours as the project shows them, no
# row.  It waits while a colour-blind preset is on, and a lamp one of our modes or shows holds keeps their colour.
LC_NAMES = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta", "white")
LC_GAME = (0xff0000, 0xff6000, 0xffd000, 0x00ff00, 0x00ffff, 0x0000ff, 0x8000ff, 0xff00ff, 0xffffff)
LC_HUES = (0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600)
LC = {"to": None, "ours": set(), "kept": set()}      # the nine colours, or None; the LEDs we hold, and those logged


def lc_parse(value):
    """The nine colours title.cfg's lamp_colours asks for, or None (off, nothing changed, not readable)."""
    to = list(LC_GAME)
    for part in (value or "").split(","):
        w = part.split()
        if len(w) != 2 or w[0].lower() not in LC_NAMES:
            if part.strip().lower() in ("", "on", "yes"):
                continue
            return None
        try:
            to[LC_NAMES.index(w[0].lower())] = int(w[1].lstrip("#"), 16) & 0xffffff
        except ValueError:
            return None
    return None if tuple(to) == LC_GAME else to


def lc_remap(rgb, to):
    """rgb (0xRRGGBB) with the nine colours changed to *to*; core/lamp_colours.py remap_to."""
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    mx, mn = max(r, g, b), min(r, g, b)
    d, h = mx - mn, 0
    if d:
        if mx == r:
            h = _ac_tdiv(600 * (g - b), d)
        elif mx == g:
            h = _ac_tdiv(600 * (b - r), d) + 1200
        else:
            h = _ac_tdiv(600 * (r - g), d) + 2400
        h %= 3600
    i = 0
    while i < 7 and h >= LC_HUES[i + 1]:
        i += 1
    j, out = (i + 1) % 8, 0
    for sh, v in ((16, r), (8, g), (0, b)):
        di, dj, dw = [((to[k] >> sh) & 255) - ((LC_GAME[k] >> sh) & 255) for k in (i, j, 8)]
        a = di + _ac_tdiv((dj - di) * (h - LC_HUES[i]), LC_HUES[i + 1] - LC_HUES[i])
        out |= max(0, min(255, v + _ac_tdiv(d * a + mn * dw, 255))) << sh
    return out


def _lc_hold(ctl):
    """Keep LC["ours"]: every light of ours goes on and off through the game's LED controller at our priority."""
    def wrap(fn, on):
        def run(*a, **k):                       # the games name the light by position or as LEDname=
            name, pri = a[0] if a else k.get("LEDname"), k.get("priority", 0)
            if isinstance(pri, int) and PRIORITY <= pri < PRIORITY + 100:
                (LC["ours"].add if on else LC["ours"].discard)(name)
            elif not on and k.get("clear_all"):
                LC["ours"].discard(name)
            return fn(*a, **k)
        return run
    for nm, on in (("enable", True), ("run_script", True), ("stop_script", False), ("disable", False)):
        fn = getattr(ctl, nm, None)
        if fn is not None:
            setattr(ctl, nm, wrap(fn, on))


class _OwnLeds(object):
    """PAD-2635: the LED controller of a game that has none (The Big Lebowski), for our lights alone: the game's own
    colours for a light we hold are kept, not shown, and the last one goes back when we let go. The same calls as
    procgame's LEDs, so pad_lamp_group does not know which it has."""

    def __init__(self, game):
        self.game, self.held, self.writing = game, {}, False     # {name: {led, script, at, due, last}}
        for cls in set(type(x) for x in _items(getattr(game, "leds", None))):
            for nm in ("color", "fade_to_color", "color_with_fade"):
                fn = getattr(cls, nm, None)
                if fn is not None:
                    setattr(cls, nm, self.wrap(getattr(fn, "__func__", fn)))
        _lc_hold(self)
        log("lamps: this game has no LED controller, so its lights are held here while a mode has them")

    def wrap(self, fn):
        def run(led, *a, **k):
            h = None if self.writing else self.held.get(getattr(led, "name", None))
            if h is None:
                return fn(led, *a, **k)
            h["last"] = (fn, a, k)
        return run

    def write(self, h, color, ms=0):
        v = int(color, 16)
        led, c = h["led"], [v >> 16 & 255, v >> 8 & 255, v & 255]
        n = len(getattr(led, "addrs", None) or c)
        if n != 3:
            c = [max(c)] * n                         # a one-colour light: how bright
        self.writing = True
        try:
            if ms and hasattr(led, "color_with_fade"):
                led.color_with_fade(c, ms)
            else:
                led.color(c)
        finally:
            self.writing = False

    def run_script(self, name, script, priority=0, repeat=True, blend=False):
        led = _item(getattr(self.game, "leds", None), name)
        h = self.held.setdefault(led.name, {"led": led, "last": None})
        h.update(script=script, at=0, due=0.0)
        self.tick(time.time())

    def enable(self, name, priority=0, color="ffffff"):
        self.run_script(name, [{"color": color, "time": 0, "fade": False}])

    def stop_script(self, name, priority=0):
        if name in self.held:
            self.held[name]["script"] = None

    def disable(self, name, priority=0):
        h = self.held.pop(name, None)
        if h is not None and h["last"]:
            fn, a, k = h["last"]
            fn(h["led"], *a, **k)
        elif h is not None:
            self.write(h, "000000")

    def tick(self, now):
        for h in list(self.held.values()):
            if h["script"] and now >= h["due"]:
                step = h["script"][h["at"] % len(h["script"])]
                h["at"] += 1
                h["due"] = now + step["time"] / 1000.0 if len(h["script"]) > 1 else float("inf")
                self.write(h, step["color"], step["time"] if step["fade"] else 0)


OWN_LEDS = {"ctl": None}


def led_controller(game):
    """The game's LED controller, or ours for a game without one."""
    ctl = getattr(game, "LEDs", None)
    if ctl is None and getattr(game, "leds", None) is not None:
        if OWN_LEDS["ctl"] is None or OWN_LEDS["ctl"].game is not game:
            OWN_LEDS["ctl"] = _OwnLeds(game)
        ctl = OWN_LEDS["ctl"]
    return ctl


def _ac_tdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def ac_remap(rgb, preset):
    """rgb (0xRRGGBB) as colour-blind preset 1 (red-green) or 2 (blue-yellow) shows it; core/accessibility.py remap."""
    if preset not in (1, 2):
        return rgb & 0xffffff
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if not d:
        return rgb & 0xffffff
    if mx == r:
        h = _ac_tdiv(600 * (g - b), d)
    elif mx == g:
        h = _ac_tdiv(600 * (b - r), d) + 1200
    else:
        h = _ac_tdiv(600 * (r - g), d) + 2400
    h %= 3600
    pts = AC_MAP[preset - 1]
    o = h
    for k in range(len(pts) - 1):
        (a, oa), (bb, ob) = pts[k], pts[k + 1]
        if a <= h < bb:
            dd = (ob - oa) % 3600
            if dd > 1800:
                dd -= 3600
            o = oa + _ac_tdiv(dd * (h - a), bb - a)
            break
    o %= 3600
    sector, f = o // 600, o % 600
    rise, fall = mn + d * f // 600, mx - d * f // 600
    r, g, b = ((mx, rise, mn), (fall, mx, mn), (mn, mx, rise), (mn, fall, mx), (rise, mn, mx), (mx, mn, fall))[sector]
    return (r << 16) | (g << 8) | b


def _ac_below_thousand(n):
    out = []
    if n >= 100:
        out += [n // 100, 28]
        n %= 100
    if n >= 20:
        out.append(20 + n // 10 - 2)
        n %= 10
    if n:
        out.append(n)
    return out


def ac_number(n):
    """The word numbers (into AC_WORDS) that say n; core/accessibility.py number_words."""
    n = int(n)
    if n <= 0:
        return [0]
    out = []
    for scale, word in ((10 ** 9, 31), (10 ** 6, 30), (10 ** 3, 29)):
        if n >= scale:
            out += _ac_below_thousand(n // scale % 1000) if n // scale < 1000 else ac_number(n // scale)
            out.append(word)
            n %= scale
    return out + _ac_below_thousand(n)


def load_access(title, mode_dir):
    """title.cfg colour_blind and spoken_scores, then the operator's saved rows (after load_levels)."""
    cvd = (title.get("colour_blind") or "off").strip().lower()
    cvd = AC_CVD_KEYS.index(cvd) if cvd in AC_CVD_KEYS else 0
    sp = (title.get("spoken_scores") or "off").strip().lower() in ("on", "yes", "1")
    ACCESS.update(cvd_on=bool(cvd), cvd=cvd, sp_on=sp, sp=0, dir=os.path.join(mode_dir, "speak"), q=[], n=0,
                  end=None, last=None, hold_t0=None, hold_said=False)
    LC["to"] = lc_parse(title.get("lamp_colours"))
    if LC["to"]:
        log("lamp colours: " + ", ".join("%s %06x" % (n, c) for n, c, was in zip(LC_NAMES, LC["to"], LC_GAME) if c != was))
    if not ac_any():
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    k = (got.get("colour_blind") or "").strip().lower()
    if ACCESS["cvd_on"] and k in AC_CVD_KEYS:
        ACCESS["cvd"] = AC_CVD_KEYS.index(k)
    if ACCESS["sp_on"] and got.get("spoken_scores"):
        ACCESS["sp"] = 1 if got["spoken_scores"].strip().lower() == "on" else 0
    if ACCESS["cvd_on"]:
        log("colour-blind inserts: %s on the settings page" % AC_CVD_NAMES[ACCESS["cvd"]])
    if ACCESS["sp_on"]:
        n = sum(1 for i in range(len(AC_WORDS)) if os.path.isfile(ac_word_path(i)))
        log("spoken scores: %s on the settings page; %d of %d words in %s" % (
            "On" if ACCESS["sp"] else "Off", n, len(AC_WORDS), ACCESS["dir"]))
        if n < len(AC_WORDS):                   # PAD-2357: a row that could say only some numbers is no use
            ACCESS["sp_on"] = False
            log("spoken scores: off, no row - it needs every word")


def ac_word_path(i):
    return os.path.join(ACCESS["dir"], "speak_%02d_%s.wav" % (i, AC_WORDS[i]))


def access_settings_text():
    text = ""
    if ACCESS["cvd_on"]:
        text += "colour_blind = %s\n" % AC_CVD_KEYS[ACCESS["cvd"]]
    if ACCESS["sp_on"]:
        text += "spoken_scores = %s\n" % ("on" if ACCESS["sp"] else "off")
    return text


def access_rows():
    rows = []
    if ACCESS["cvd_on"]:
        def put_cvd(i):
            ACCESS["cvd"] = i
            log("colour-blind inserts: %s" % AC_CVD_NAMES[i])
        rows.append((AC_CVD_ROW, list(AC_CVD_NAMES), ACCESS["cvd"], put_cvd))
    if ACCESS["sp_on"]:
        def put_sp(i):
            ACCESS["sp"] = i
        rows.append((AC_SP_ROW, ["Off", "On"], ACCESS["sp"], put_sp))
    return rows


def _ac_colour(c, name):
    """One colour on its way to an LED (a hex text or [r, g, b]), remapped; the same kind back."""
    p, to = ACCESS["cvd"], LC["to"]
    if not p and (not to or name in LC["ours"]):
        if to and name not in LC["kept"] and len(LC["kept"]) < 8:
            LC["kept"].add(name)
            log("lamp colours: led %s keeps our own %s" % (name, c))
        return c
    if isinstance(c, basestring if sys.version_info[0] < 3 else str):
        s = c.strip().lstrip("#")
        if len(s) != 6:
            return c
        v = int(s, 16)
        o = ac_remap(v, p) if p else lc_remap(v, to)
        out = "%06x" % o
    elif isinstance(c, (list, tuple)) and len(c) >= 3:
        v = (int(c[0]) & 255) << 16 | (int(c[1]) & 255) << 8 | int(c[2]) & 255
        o = ac_remap(v, p) if p else lc_remap(v, to)
        out = type(c)([o >> 16 & 255, o >> 8 & 255, o & 255] + list(c[3:]))
    else:
        return c
    if o != v:
        if v not in ACCESS["seen"]:
            ACCESS["seen"].add(v)
            ACCESS["count"] += 1
        if ACCESS["said"] < 8:
            ACCESS["said"] += 1
            log("%s: led %s shown %06x for the game's %06x" % (
                "colour-blind inserts" if p else "lamp colours", name, o, v))
    return out


def hook_leds(game):
    """Wrap the LED driver's three colour writes once, so every colour the machine shows goes through _ac_colour."""
    if ACCESS["hooked"] or not (ACCESS["cvd_on"] or LC["to"]):
        return
    what = "colour-blind inserts" if ACCESS["cvd_on"] else "lamp colours"
    leds = _items(getattr(game, "leds", None))
    if not leds:
        log("%s: this game has no LEDs" % what)
        return
    if LC["to"] and getattr(game, "LEDs", None) is not None:
        _lc_hold(game.LEDs)
    classes = []                                # PAD-2357: a game can have more than one LED class
    for x in leds:
        if type(x) not in classes:
            classes.append(type(x))

    def wrap(fn):
        def run(self, color, *a, **k):
            if ACCESS["depth"] or len(getattr(self, "addrs", None) or (0, 0, 0)) != 3:
                return fn(self, color, *a, **k)         # a one-colour lamp takes a brightness, not a colour
            ACCESS["depth"] += 1
            try:
                try:
                    color = _ac_colour(color, getattr(self, "name", "?"))
                except Exception:
                    pass
                return fn(self, color, *a, **k)
            finally:
                ACCESS["depth"] -= 1
        return run
    ACCESS["hooked"] = True
    for cls in classes:
        done = []
        for nm in ("color", "fade_to_color", "color_with_fade"):
            fn = getattr(cls, nm, None)
            if fn is not None:
                setattr(cls, nm, wrap(getattr(fn, "__func__", fn)))
                done.append(nm)
        log("%s: %d LEDs, %s.%s remapped" % (
            what, sum(1 for x in leds if type(x) is cls), cls.__name__, "/".join(done)))


def ac_ball_end(game):
    p = _player_index(game) + 1
    sc = _all_scores(game)
    ACCESS["end"] = (p, sc[p - 1] if p - 1 < len(sc) else 0)


def ac_say(p0, p1, scores, why):
    if ACCESS["q"]:
        return
    q = []
    for p in range(p0, p1 + 1):
        s = scores[p - 1] if p - 1 < len(scores) else 0
        if p0 != p1 and not s:
            continue
        q += [32, p] + ac_number(s)
    if not q and p0 != p1:
        q = [32, 1, 0]
    log('spoken scores: %s - says "%s"' % (why, " ".join(AC_WORDS[i] for i in q)))
    ACCESS["q"], ACCESS["n"], ACCESS["busy_to"] = q, len(q), 0.0


def _ac_play(i):
    """Play word i over whatever is playing -> its length in seconds."""
    return play_voice(ac_word_path(i), i)


def play_voice(path, i):
    """Play the WAV at *path* (kept as *i*) over whatever is playing -> its length in seconds."""
    if AV.current() is not None:
        import wave
        w = wave.open(path, "rb")
        try:
            secs = w.getnframes() / float(w.getframerate())
        finally:
            w.close()
        AV.current().sound.say(path)
        return secs
    vol = ACCESS["volume"]
    vol = 1.0 if vol is None else max(0.0, min(1.0, float(vol())))
    try:
        from pygame import mixer
    except ImportError:         # American Pinball: its procgame plays through SDL2's own mixer (PAD-2357)
        return _ac_play_sdl2(path, i, vol)
    s = ACCESS["snd"].get(i)
    if s is None:
        s = ACCESS["snd"][i] = mixer.Sound(path)
    s.set_volume(vol)
    s.play()
    return s.get_length()


def _ac_play_sdl2(path, i, vol):
    from ctypes import byref, c_int, c_ushort
    from sdl2 import sdlmixer as M
    s = ACCESS["snd"].get(i)
    if s is None:
        s = M.Mix_LoadWAV(path.encode("utf-8"))
        if not s:
            raise RuntimeError("SDL2's mixer did not load it: %s" % M.Mix_GetError())
        ACCESS["snd"][i] = s
    M.Mix_VolumeChunk(s, int(vol * 128))
    if M.Mix_PlayChannelTimed(-1, s, 0, -1) < 0:
        raise RuntimeError("SDL2's mixer did not play it: %s" % M.Mix_GetError())
    rate, fmt, chans = c_int(), c_ushort(), c_int()
    M.Mix_QuerySpec(byref(rate), byref(fmt), byref(chans))
    # a loaded sound is in the mixer's own format; the format's low byte is its bits a sample
    return s.contents.alen / float(max(1, rate.value * chans.value * ((fmt.value & 0xFF) // 8)))


def ac_tick(now, page):
    if ACCESS["cvd_on"]:
        n, p = ACCESS["count"], ACCESS["cvd"]
        if n != ACCESS["said_n"] and (p != ACCESS["said_p"] or now - ACCESS["said_at"] >= 10.0):
            ACCESS.update(said_n=n, said_p=p, said_at=now)
            log("colour-blind inserts: %s, %d colours shown remapped" % (AC_CVD_NAMES[p], n))
    if not ACCESS["sp_on"]:
        return
    on = ACCESS["sp"] == 1
    end, ACCESS["end"] = ACCESS["end"], None
    if end is not None and on:
        last = ACCESS["last"]
        if last and last[0] == end[0] and last[1] == end[1] and now - last[2] < AC_AGAIN:
            log("spoken scores: player %d's ball ended again at the same score - said once" % end[0])
        else:
            ACCESS["last"] = (end[0], end[1], now)
            scores = [0] * max(4, end[0])
            scores[end[0] - 1] = end[1]
            ac_say(end[0], end[0], scores, "the ball ended")
    held = (on and page.left and page.down.get(page.left) and not page.down.get(page.right) and not page.open
            and not PRACTICE["open"] and not _in_game(page.game))
    if not held:
        ACCESS["hold_t0"], ACCESS["hold_said"] = None, False
    elif ACCESS["hold_t0"] is None:
        ACCESS["hold_t0"] = now
    elif not ACCESS["hold_said"] and now - ACCESS["hold_t0"] >= AC_HOLD:
        ACCESS["hold_said"] = True
        ac_say(1, 4, _all_scores(page.game), "the left flipper button held in attract")
    if ACCESS["q"] and now >= ACCESS["busy_to"]:
        i = ACCESS["q"].pop(0)
        try:
            ACCESS["busy_to"] = now + _ac_play(i) + AC_GAP
        except Exception:
            log("spoken scores: %s did not play: %s" % (os.path.basename(ac_word_path(i)), traceback.format_exc()))
            ACCESS["q"] = []
            return
        if not ACCESS["q"]:
            log("spoken scores: %d words played" % ACCESS["n"])


# ============================================================================ saved progress (PAD-2133)
# A blocks variable whose reset is "saved" (each player's) or "saved_all" (everyone's) is kept over games and power
# cycles in pad_saved.progress beside pad_settings.cfg (padblocks_proc.SavedStore, tools/jjp_emu/padsaved.h in
# Python).  The build writes title.cfg `saved = 1` when a mode keeps one; a Saved Progress row (Keep, Clear) goes on
# the settings page.  It is read at boot and at each game's start: Clear empties the store, and the row is Keep
# again.  Missing from pad_settings.cfg means Clear.  The game's own factory reset leaves the store alone.
SV_NAMES = ("Keep", "Clear")
SV_KEYS = ("keep", "clear")
SV_ROW = "Saved Progress"
SV_HELP = "Clear wipes saved mode progress. Clear by default."
SV_FILE = "pad_saved.progress"
SAVED = {"on": False, "row": 1, "store": None}


def saved_path():
    return os.path.join(os.path.dirname(LEVELS["path"] or os.path.join(MODE_DIR, SETTINGS_FILE)), SV_FILE)


def load_saved(title, modes):
    """The row is on when title.cfg says saved = 1 or a mode keeps a saved variable; then the operator's choice
    (pad_settings.cfg, missing = Clear), the store, and the boot's check of the row (after load_levels)."""
    on = to_int(title.get("saved", "0"), 0) == 1 or any(
        m.get("blocks") is not None and m["blocks"].skey for m in modes)
    SAVED.update(on=on, row=1, store=None)
    if not on:
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    SAVED["row"] = SV_KEYS.index(got["saved_progress"]) if got.get("saved_progress") in SV_KEYS else 1
    SAVED["store"] = PBK.SavedStore(log)
    SAVED["store"].load(saved_path())
    saved_check("boot")


def saved_check(when):
    """The Saved Progress row read Clear: the store emptied, the row Keep again (saved in pad_settings.cfg)."""
    st = SAVED["store"]
    if st is None or SAVED["row"] != 1:
        return
    st.clear("SAVED PROGRESS read Clear")
    SAVED["row"] = 0
    try:
        save_levels()
    except Exception as e:
        log("settings: %s NOT saved: %s" % (LEVELS["path"], e))
    log("saved progress: cleared (SAVED PROGRESS read Clear, %s); the row is Keep again" % when)


# ============================================================================ Prolonged Competition (PAD-2131)
# title.cfg `competition = on` puts a Prolonged Competition row (Off, On; Off by default) on the settings page,
# Stern's COMPETITION / UNTIL POWERED OFF.  On, every game is a competition game until the machine is switched off:
# no handicap (difficulty Normal), no co-op or teams, Python's random (the game's draws) seeded at each ball start
# from the ball number alone (every player's ball 2 starts from the same draws), and the score feed reports
# "competition".  At power on the row reads Off again.  tools/jjp_emu/mkjjpmodes.py COMP_ROW is the reference.
CP_NAMES = ("Off", "On")
CP_ROW = "Prolonged Competition"
CP_HELP = "Fair games for all until it is switched off. Off by default."
CP_SEED = 2131000                       # + the ball number: the seed of a competition game's ball
COMP = {"on": False, "row": 0, "game": 0}


def load_comp(title):
    """title.cfg's competition, then the operator's choice (pad_settings.cfg), put back to Off: a power on ends it
    (after load_levels)."""
    on = (title.get("competition", "") or "").strip().lower() in ("on", "yes")
    COMP.update(on=on, row=0, game=0)
    if not on:
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    if got.get("competition") == "on":
        try:
            save_levels()
            log("competition: power on - row was On, now Off")
        except Exception as e:
            log("competition: power on - row was On, FAIL - %s NOT saved: %s" % (LEVELS["path"], e))
    else:
        log("competition: power on - the row is Off")


# ============================================================================ captions (PAD-2489)
# padcaptions.py has the words and their timing; here is what the game plays, and the screen.  A callout is followed by
# its own Sound object: the one of the key's recordings that is heard is the one whose words show, whenever the game's
# queue gets to it.
CC_TAKES = {}                           # key -> [(live, (seconds, words))]: its recordings that have words
CC_DEPTH = PRIORITY + 55                # over the panels and the page, under the photos


def _cc_title(mode_dir):
    try:
        return parse(_read(os.path.join(mode_dir, "title.cfg"))).get("captions", "")
    except (IOError, OSError):
        return ""


def hook_captions(mode_dir=None):
    """Patch procgame's SoundController before the game builds it, when captions are on (an apiav title's sounds are
    heard in padapiav.py)."""
    d = mode_dir or MODE_DIR
    if not CC.C.load(_cc_title(d), d):
        return
    from procgame import sound as pg_sound
    cls = pg_sound.SoundController
    if hasattr(cls, "_play"):           # American Pinball's older games: their own queues end in _play()
        orig = cls._play
        playing = getattr(pg_sound, "Mix_Playing", None) or pg_sound.sdlmixer.Mix_Playing

        def _play(self, key, *a, **k):
            entry = None
            try:                        # it plays the first of the list and shuffles after
                entry = CC.C.find(self.sounds[key][0].path)
            except Exception:
                pass
            ch = orig(self, key, *a, **k)
            if entry and ch is not None and ch >= 0:
                CC.C.say(entry, lambda: bool(playing(ch)))
            return ch
        cls._play = _play
        return
    reg = cls.register_sound

    def register_sound(self, key, sound_file, *a, **k):
        had = list(_snd_objs(self.sounds[key])) if key in self.sounds else []
        r = reg(self, key, sound_file, *a, **k)
        try:
            entry = CC.C.find(os.path.abspath(sound_file))
            for s in _snd_objs(self.sounds[key]) if entry and key in self.sounds else ():
                if not any(s is x for x in had):
                    CC_TAKES.setdefault(key, []).append((lambda s=s: s.get_num_channels() > 0, entry))
        except Exception:
            log("captions: %s: %s" % (key, traceback.format_exc()))
        return r
    cls.register_sound = register_sound

    def wrapped(f):
        def wrap(self, *a, **k):
            r = f(self, *a, **k)
            try:
                CC.C.played(CC_TAKES.get(a[0] if a else k.get("key")))
            except Exception:
                log("captions: %s" % traceback.format_exc())
            return r
        return wrap
    for nm in ("play", "play_voice"):
        if hasattr(cls, nm):
            setattr(cls, nm, wrapped(getattr(cls, nm)))


def load_captions(title, mode_dir, parts=None):
    """title.cfg's captions and their words, then the operator's choices (pad_settings.cfg; missing is Off)."""
    c = CC.C
    if not c.load(title.get("captions", ""), mode_dir, parts or [p[0] for p in CC.PARTS]):
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    c.saved(got)
    log("captions: the row is %s, %d callouts have words, %s" % (CC.NAMES[c.row], len(c.lines), " ".join(
        p[4][c.look[p[0]]] for p in CC.PARTS if p[0] in c.parts)))


class CcLayer(object):
    """The words over the screen of a game that draws procgame layers, or apiav's stand-ins for them."""

    def __init__(self, mode):
        self.mode, self.game, self.dmd = mode, mode.game, AV.dmd_of(mode.game)
        self.size, self.font = _display_size(mode.game), _font(mode.game, "")
        AV.Z.setdefault("captions", 950000)
        if self.font is None:
            raise ValueError("the game has no font of its own to write with")

    def measure(self, text, size):
        return _fit(self.font, text, 1 << 20, size)[1]

    def fits(self, look):
        size = self.letters(look)[0]
        return lambda t: self.measure(t, size)[0] <= self.size[0] * CC.WIDTH

    def letters(self, look):
        k = self.size[1] / 768.0
        return [max(8, int(round(v * k))) for v in CC.SIZES[look["size"]]]

    def show(self, lines, look, said=None):
        W, H = self.size
        size, step = self.letters(look)
        wide = [self.measure(t, size) for t in lines]
        w = min(W, int(max(x[0] for x in wide) + size * 0.9))
        h = int(step * len(lines) + size * 0.4)
        f = self.dmd.Frame(w, h)
        if CC.ALPHA[look["back"]]:
            f.fill_rect(0, 0, w, h, (0, 0, 0, CC.ALPHA[look["back"]]))
        for i, t in enumerate(lines if said is None else said):     # each where its whole line goes: no word moves
            x, y = int((w - wide[i][0]) / 2), int(size * 0.2 + step * i + (step - wide[i][1]) / 2)
            if not look["back"]:                         # no box: the letters get an edge
                e = max(1, size // 16)
                for dx, dy in ((-e, -e), (e, -e), (-e, e), (e, e), (-e, 0), (e, 0), (0, -e), (0, e)):
                    self.font.draw(f, t, x + dx, y + dy, (0, 0, 0), None, font_size=size)
            self.font.draw(f, t, x, y, CC.RGB[look["color"]], None, font_size=size)
        layer = self.dmd.FrameLayer(opaque=False, frame=f)
        layer.set_target_position((W - w) // 2, int(H * 0.05) if look["place"] else int(H * 0.95) - h)
        self.mode.layer = self.dmd.GroupedLayer(W, H, [layer], opaque=False)

    def off(self):
        self.mode.layer = None


class CcUnity(object):
    """The words on Alice Cooper: texts of its Unity player's, in its one font, with black copies around each."""
    SIZE = 9
    EDGE = ((-2, -2), (2, -2), (-2, 2), (2, 2))
    NAMES = tuple("pad_cap%d%s" % (i, e) for i in (0, 1) for e in ("_b0", "_b1", "_b2", "_b3", ""))

    def __init__(self, mode):
        self.tcp, self.up = unity_client(mode.game), None
        clear = self.tcp.unload_assets

        def unload_assets(*a, **k):                      # the game clears the screen as its own modes come and go
            r = clear(*a, **k)
            if self.up:
                self.show(*self.up)
            return r
        self.tcp.unload_assets = unload_assets

    def fits(self, _look):
        return lambda t: len(t) * self.SIZE * UNITY_CHAR * 0.8 <= UNITY_W * CC.WIDTH

    @staticmethod
    def left(text):
        """Where a centered line starts, by how wide its letters are in a plain sans font (the player does not say)."""
        w = sum(1.6 if c in u"ijlI.,'!|:; " else 2.4 if c in u"frt-()\"" else 4.8 if c in u"mwMW" else
                3.7 if c.isupper() else 3.05 for c in text)
        return int(UNITY_W // 2 - w * CcUnity.SIZE * 0.8 / 2)

    def show(self, lines, look, said=None):
        self.off()
        self.up = (lines, look, said)
        step = int(self.SIZE * UNITY_LINE * 1.15)
        y = 26 if look["place"] else UNITY_H - 18 - step * (len(lines) - 1)
        for i, t in enumerate(lines if said is None else said):
            if not t:
                continue
            # by word a line starts at its left, or its words would move as others come; whole it is centered
            x, just = (UNITY_W // 2, "center") if said is None or said is lines else (self.left(lines[i]), "left")
            # the message is a quoted dict
            t = t.replace(u"'", u"\u2019").replace(u"\\", u"").replace(u"|", u"").replace(u"#", u"").encode("utf-8")
            t = t if sys.version_info[0] < 3 else t.decode("utf-8")
            cap, (cr, cg, cb) = "pad_cap%d" % i, [c / 255.0 for c in CC.RGB[look["color"]]]
            for n, (dx, dy) in enumerate(self.EDGE):
                self.tcp.append_text("%s_b%d" % (cap, n), x + dx, y + step * i + dy, UNITY_DEPTH - 49, t,
                                     self.SIZE, 0, 0, 0, justify=just, layer=UNITY_LAYER)
            self.tcp.append_text(cap, x, y + step * i, UNITY_DEPTH - 50, t, self.SIZE, cr, cg, cb,
                                 justify=just, layer=UNITY_LAYER)

    def off(self):
        if self.up:
            self.up = None
            for n in self.NAMES:
                self.tcp.remove_text(n)


def make_captions(game, base=None, screen=None):
    """The mode that shows the words, over everything of the game's, in a game and out of one; *base* and *screen* are
    Dutch Pinball's."""
    if base is None:
        from procgame.game.advancedmode import AdvancedMode as base
    av = AV.on(game)
    if av is not None:
        av.sound.hear_callouts(CC.C)
    return AV.mode_class(game, _captions_class(base), "captions")(
        game, screen or (CcUnity if unity_client(game) is not None else CcLayer))


def _captions_class(base):
    class PadCaptions(base):
        def __init__(self, game, screen):
            super(PadCaptions, self).__init__(game=game, priority=CC_DEPTH, mode_type=getattr(base, "System", 1))
            self.layer = None
            self.shown, self.failed = None, False
            self.screen = screen(self)
            q = getattr(game, "modes", None)
            if q is not None and self not in q:
                q.add(self)

        def mode_tick(self):
            if self.failed:
                return
            try:
                now = time.time()
                n = CC.C.tick(now)
                if n is None:
                    if self.shown is not None:
                        self.shown = None
                        self.screen.off()
                    return
                part = CC.C.page(n, self.screen.fits(CC.C.look), now)
                if part is None:                         # nothing said yet: no empty box, nor the last one's words
                    if self.shown is not None:
                        self.shown = None
                        self.screen.off()
                    return
                if self.shown is None or self.shown[0] is not n or self.shown[1] is not part:
                    if self.shown is None or self.shown[0] is not n:
                        log("captions: %s" % n["words"].encode("ascii", "replace").decode("ascii"))
                    self.shown = (n, part)
                    self.screen.show(part[0], CC.C.look, part[1])
            except Exception:
                log("captions: off: %s" % traceback.format_exc())
                self.failed = True
                self.layer = None
    return PadCaptions


# ============================================================================ quiet hours (PAD-2488)
# title.cfg `quiet_hours = on | <start> <end> [<volume>]` puts a Quiet Hours row (Off, On; Off by default) on the
# settings page (tools/jjp_emu/mkjjpmodes.py QUIET_ROW, parse_quiet).  On, between the two times by the machine's own
# clock, the game plays no louder than <volume> (in the units of its own volume setting; half of what it is set to when
# there is none) and its knocker and shaker coils are not fired.  The game's own setting is never changed: the cap sits
# where the game hands its volume on, so a volume changed at night is kept and heard in the morning.
QH_NAMES = ("Off", "On")
QH_ROW = "Quiet Hours"
QH_HELP = "Lower volume at night, no knocker or shaker. Off by default."
QH_CHECK = 3.0                          # seconds between looks at the clock and the volume
QH_YEAR = 2024                          # an earlier year is a clock nobody set: never quiet
QH_COILS = ("knocker", "shaker")
QH_CALLS = ("pulse", "future_pulse", "patter", "pulsed_patter", "schedule", "enable")
QUIET = {"on": False, "row": 0, "start": 0, "end": 0, "night": None, "quiet": False, "next": 0.0, "seen": 0,
         "back": None, "at": None, "dropped": {}, "failed": False}


def parse_quiet(v):
    """title.cfg quiet_hours -> None when off or wrong, else (start, end, volume or None), minutes after midnight."""
    w = (v or "").strip().lower().split()
    if w in (["on"], ["yes"]):
        w = ["22:00", "08:00"]
    if len(w) not in (2, 3):
        return None
    try:
        t = []
        for x in w[:2]:
            h, m = x.split(":")
            t.append(int(h) * 60 + int(m))
        return t[0], t[1], int(w[2]) if len(w) == 3 else None
    except ValueError:
        return None


def quiet_inside(now, start, end):
    """Whether minute *now* is from *start* up to *end* (they may pass midnight; the same = never)."""
    return start <= now < end if start <= end else now >= start or now < end


def load_quiet(title):
    """title.cfg's quiet_hours, then the operator's choice (pad_settings.cfg; missing is Off)."""
    got = parse_quiet(title.get("quiet_hours", ""))
    QUIET.update(on=got is not None, row=0, quiet=False, next=0.0, seen=0, back=None, dropped={}, failed=False)
    if got is None:
        return
    QUIET.update(start=got[0], end=got[1], night=got[2])
    saved = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            saved = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    if (saved.get("quiet_hours") or "").strip().lower() == "on":
        QUIET["row"] = QUIET["seen"] = 1
    log("quiet hours: the row is %s, %02d:%02d to %02d:%02d, volume %s" % (
        (QH_NAMES[QUIET["row"]],) + divmod(got[0], 60) + divmod(got[1], 60)
        + ("half" if got[2] is None else got[2],)))


class _QuietAmixer(object):
    """American Pinball: the sound controller sets the sound card with `amixer ... sset <control> <n>%`, n from its
    volume_levels (12 of them for 0 to 11, or 23 for 0 to 11 in halves).  Its amixer calls are capped on the way out."""

    def __init__(self, sc, mod):
        self.sc, self.cap = sc, None
        me, real = self, mod.call

        def call(args, *a, **k):
            if me.cap is not None and isinstance(args, (list, tuple)) and "sset" in args:
                args = [me.capped(x) for x in args]
            return real(args, *a, **k)
        mod.call = call

    def capped(self, x):
        try:
            return "%s%%" % min(float(x[:-1]), self.cap) if x.endswith("%") else x
        except (ValueError, AttributeError):
            return x

    def step(self):
        return 2 if len(self.sc.volume_levels) > 12 else 1

    def now(self):
        lv = self.sc.volume_levels
        v = self.sc.volume
        return min(range(len(lv)), key=lambda i: abs(lv[i] - v)) / float(self.step())

    def set(self, night):
        lv = self.sc.volume_levels
        self.cap = None if night is None else 100.0 * lv[max(0, min(len(lv) - 1, int(night * self.step())))]
        v = self.sc.volume
        self.sc.volume = None                   # some builds do nothing when the volume is the one they have
        try:
            self.sc.set_volume(v)
        finally:
            self.sc.volume = v


class _QuietPygame(object):
    """Alice Cooper, Rick and Morty: `volume` of the sound controller goes into every sound it plays.  It reads as no
    more than the cap, except to the game's own volume keys and menu, which see and keep the real one.  So does the
    `volume_list` a sound with a level of its own (Rick and Morty's cable clips) takes it from."""

    KEYS = ("volume_up", "volume_down", "get_volume_idx", "set_volume_idx")

    def __init__(self, sc):
        self.sc, self.cap, self.real = sc, None, False
        me, k = self, type(sc)

        def get(s):
            v = s.__dict__["volume"]
            return v if me.cap is None or me.real else min(v, me.cap)

        def put(s, v):
            # the game's ducking sets the volume it read: the cap itself, which is not the operator's
            if me.cap is None or me.real or v != min(s.__dict__.get("volume", v), me.cap):
                s.__dict__["volume"] = v

        def levels(s):
            lv = s.__dict__["volume_list"]
            return lv if me.cap is None or me.real else [min(x, me.cap) for x in lv]
        k.volume = property(get, put)
        k.volume_list = property(levels, lambda s, v: s.__dict__.__setitem__("volume_list", v))
        for name in self.KEYS:
            f = getattr(sc, name, None)
            if callable(f):
                setattr(sc, name, self.key(f))

    def key(self, f):
        def pressed(*a, **k):
            was, self.real = self.real, True
            try:
                return f(*a, **k)
            finally:
                self.real = was
                if self.cap is not None and not was:
                    self.apply()
        return pressed

    def apply(self):
        self.sc._SoundController__set_volume(self.sc.volume)

    def now(self):
        lv = self.sc.__dict__["volume_list"]
        v = self.sc.__dict__["volume"]
        return min(range(len(lv)), key=lambda i: abs(lv[i] - v))

    def set(self, night):
        lv = self.sc.__dict__["volume_list"]
        self.cap = None if night is None else lv[max(0, min(len(lv) - 1, int(night)))]
        self.apply()


class _QuietDp(object):
    """The Big Lebowski: every sound asks get_sfx_volume, get_voice_volume or get_music_volume, each its own setting
    times master_volume (0 to 100); the music asks at every tick."""

    def __init__(self, sc):
        self.sc, self.cap = sc, None
        for name in ("get_sfx_volume", "get_voice_volume", "get_music_volume"):
            setattr(sc, name, self.capped(getattr(sc, name)))

    def capped(self, f):
        def volume(*a, **k):
            v, m = f(*a, **k), self.sc.master_volume
            return v if self.cap is None or m <= self.cap else v * self.cap / float(m)
        return volume

    def now(self):
        return self.sc.master_volume

    def set(self, night):
        self.cap = night


def quiet_back(game):
    """How this game's volume is capped, found once per sound controller; None when nothing here fits it."""
    snd = getattr(game, "sound", None)
    sc = snd._sc() if hasattr(snd, "_sc") else getattr(snd, "sc", snd) if getattr(snd, "pad_apiav", False) else snd
    if sc is None:
        return None
    back = QUIET["back"]
    if back is not None and back.sc is sc:
        return back
    mod = sys.modules.get(type(sc).__module__)
    if hasattr(sc, "volume_levels") and callable(getattr(mod, "call", None)):
        back = _QuietAmixer(sc, mod)
    elif hasattr(sc, "volume_list") and hasattr(sc, "_SoundController__set_volume"):
        back = _QuietPygame(sc)
    elif hasattr(sc, "master_volume") and hasattr(sc, "get_sfx_volume"):
        back = _QuietDp(sc)
    else:
        return None
    QUIET["back"] = back
    return back


def quiet_coils(game):
    """Every driver class of the game's coils drops a knocker or shaker call while it is quiet; -> those coils.  A
    disable always goes."""
    found = []
    try:
        items = list(_items(getattr(game, "coils", None)))
    except Exception:
        items = []
    for c in items:
        if any(w in str(getattr(c, "name", "")).lower() for w in QH_COILS):
            found.append(c)
    for k in set(type(c) for c in found):
        for name in QH_CALLS:
            orig = k.__dict__.get(name) or getattr(k, name, None)
            if orig is None or getattr(orig, "_pad_quiet", False):
                continue

            def make(orig, name):
                def call(drv, *a, **kw):
                    n = str(getattr(drv, "name", ""))
                    if QUIET["quiet"] and any(w in n.lower() for w in QH_COILS):
                        if n not in QUIET["dropped"]:
                            log("quiet hours: %s.%s not fired" % (n, name))
                        QUIET["dropped"][n] = QUIET["dropped"].get(n, 0) + 1
                        return None
                    return orig(drv, *a, **kw)
                call._pad_quiet = True
                return call
            setattr(k, name, make(orig, name))
    return found


def quiet_check(game):
    """Look at the clock: cap the volume and hold the coils inside the hours, let go outside them."""
    t = time.localtime()
    want = bool(QUIET["row"]) and t.tm_year >= QH_YEAR and quiet_inside(
        t.tm_hour * 60 + t.tm_min, QUIET["start"], QUIET["end"])
    was = QUIET["quiet"]
    old = QUIET["back"]
    if not want and not was:
        return
    back = quiet_back(game)
    if want == was and back is old:
        # half of the machine's own volume: that one was changed (or only now set, as the game starts)
        if back is not None and QUIET["night"] is None and back.now() != QUIET["at"]:
            QUIET["at"] = back.now()
            back.set(QUIET["at"] / 2.0)
            log("quiet hours: volume %g -> %g" % (QUIET["at"], QUIET["at"] / 2.0))
        return
    coils = quiet_coils(game)
    now = QUIET["at"] = back.now() if back is not None else 0
    night = None
    if want:
        night = now / 2.0 if QUIET["night"] is None else QUIET["night"]
        if not was:
            for c in coils:
                try:
                    c.disable()
                except Exception:
                    pass
            QUIET["dropped"] = {}
    QUIET["quiet"] = want
    if back is not None:
        back.set(night)
    held = sorted(set(str(c.name) for c in coils))
    if want:
        log("quiet hours: on (%02d:%02d, volume %s, %s)" % (t.tm_hour, t.tm_min, (
            "%g -> %g" % (now, min(now, night))) if back is not None else "NOT capped, no sound control found",
            "%s off" % " and ".join(held) if held else "no knocker or shaker"))
    else:
        log("quiet hours: off (%02d:%02d, volume %g, not fired: %s)" % (
            t.tm_hour, t.tm_min, now, " ".join("%s %d" % x for x in sorted(QUIET["dropped"].items())) or "nothing"))


def qh_tick(game, now):
    """Every pass of the page and of a game's modes: attract is quiet too."""
    if not QUIET["on"] or (now < QUIET["next"] and QUIET["row"] == QUIET["seen"]):
        return
    QUIET.update(next=now + QH_CHECK, seen=QUIET["row"])
    try:
        quiet_check(game)
    except Exception:
        if not QUIET["failed"]:
            QUIET["failed"] = True
            log("quiet hours: FAIL: %s" % traceback.format_exc())


# ============================================================================ inactivity pauses timers (PAD-2164)
# title.cfg `idle_pause = on` puts an Inactivity Pauses Timers row (Off, On; On by default) on the settings page,
# Stern's ALLOW INACTIVITY TO PAUSE TIMERS (tools/jjp_emu/mkjjpmodes.py IDLE_ROW).  On, in single-ball play, after
# IP_SECONDS with no playfield switch the game's own timers wait and our mode clocks with them; the next playfield
# switch runs them on.  The game's own pause, by what the game has: game.pause_timers(force) (Spooky, Rick and Morty),
# else each mode's pause_all_delays() and evt_pause_timer (American Pinball, Houdini), else our clocks only.  Only a
# pause of ours is undone, and ball search and the trough always run.
IP_NAMES = ("Off", "On")
IP_ROW = "Inactivity Pauses Timers"
IP_HELP = "Timers wait after 6 seconds with no play. On by default."
IP_SECONDS = 6                          # core/idle_pause.py SECONDS
IP_KEEP = ("search", "trough", "padruntime", "padmodes", "service", "attract")   # modes whose delays never wait
IDLE = {"on": False, "row": 1, "last": 0.0, "paused": None, "held": []}


def load_idle(title):
    """title.cfg's idle_pause, then the operator's choice (pad_settings.cfg; missing is On)."""
    on = (title.get("idle_pause", "") or "").strip().lower() in ("on", "yes")
    IDLE.update(on=on, row=1, last=0.0, paused=None, held=[])
    if not on:
        return
    got = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            got = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    if (got.get("idle_pause") or "").strip().lower() == "off":
        IDLE["row"] = 0
    log("idle_pause: the row is %s" % IP_NAMES[IDLE["row"]])


def idle_pause(game, me):
    """Pause the game's own timers; how ("game", "delays" or "ours"), or None when the game said no."""
    if callable(getattr(game, "pause_timers", None)) and callable(getattr(game, "resume_timers", None)):
        if getattr(game, "timers_paused", False):
            return None                                  # the game's own pause (a ball trap): leave it be
        try:
            game.pause_timers(force=True)
        except TypeError:
            game.pause_timers()
        return "game" if getattr(game, "timers_paused", True) else None
    held = []
    for m in list(getattr(getattr(game, "modes", None), "modes", None) or ()):
        n = type(m).__name__.lower()
        if m is me or any(k in n for k in IP_KEEP) or not callable(getattr(m, "pause_all_delays", None)):
            continue
        try:
            m.pause_all_delays()
            held.append(m)
        except Exception:
            log("idle_pause: %s pause_all_delays FAIL: %s" % (type(m).__name__, traceback.format_exc()))
    IDLE["held"] = held
    if held:
        _notify(game, "evt_pause_timer")
        return "delays"
    return "ours"


def idle_resume(game, how):
    if how == "game":
        try:
            game.resume_timers(force=True)
        except TypeError:
            game.resume_timers()
    elif how == "delays":
        for m in IDLE["held"]:
            try:
                m.resume_all_delays()
            except Exception:
                log("idle_pause: %s resume_all_delays FAIL: %s" % (type(m).__name__, traceback.format_exc()))
        _notify(game, "evt_resume_timer")
    IDLE["held"] = []


def _notify(game, evt):
    f = getattr(game, "notifyModes", None)
    if callable(f):
        try:
            f(evt)
        except Exception:
            log("idle_pause: %s FAIL: %s" % (evt, traceback.format_exc()))


def comp_reseed(ball):
    """A competition game's ball: Python's random seeded from the ball number (the seed, or None)."""
    if not COMP["game"]:
        return None
    import random
    seed = CP_SEED + max(0, ball)
    random.seed(seed)
    return seed


# ============================================================================ co-op and teams (PAD-2137)
# title.cfg `coop = on | coop | teams` puts a Co-op Play row (Off, Co-op, Teams) on the settings page; it is read at
# each game's start.  It changes our modes and our screens, never the game's own rules or scores.  In a co-op game
# every player is side 1; in a teams game players 1 and 3 are side 1, players 2 and 4 side 2.  A side shares the
# modes' progress (start counts, start_once / start_max marks, combos, start_score by the side's total, the blocks'
# "played" marks).  With 2 or more players the sides' scores show for 4 s at each ball start.  At the game's end a
# co-op game's total goes against the best for its team size (pad_coop.scores beside pad_settings.cfg) and a teams
# game shows the winner, ~10 s in attract.  The score feed reports "cooperation" / "team" (Stern's words).
# tools/jjp_emu/mkjjpmodes.py parse_coop / coop_team are the reference.
CO_NAMES = ("Off", "Co-op", "Teams")
CO_KEYS = ("off", "coop", "teams")
CO_ROW = "Co-op Play"
CO_FILE = "pad_coop.scores"
CO_BANNER = 4.0                 # the team score at each ball start, seconds
CO_RESULT = 10.0                # the game's result in attract, seconds
COOP = {"on": False, "def": 1, "style": 1, "game": 0, "best": {2: 0, 3: 0, 4: 0}, "path": None, "result": None}


def parse_coop(v):
    """title.cfg coop = off | on | coop | teams -> (on, default index into CO_NAMES), or None when it cannot be read."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return False, 1
    if w in ("on", "yes", "coop", "co-op"):
        return True, 1
    if w in ("teams", "team"):
        return True, 2
    return None


def coop_team(style, p):
    """The side player *p* (1-4) plays for: *style* 1 co-op (all side 1), 2 teams (1 and 3 / 2 and 4), else *p*."""
    if p < 1:
        return 0
    return 1 if style == 1 else ((p - 1) & 1) + 1 if style == 2 else p


def side_scores(style, scores):
    """{side: its players' scores added up} of *scores* (players 1..4 in order)."""
    out = {}
    for i, s in enumerate((scores or [])[:4]):
        t = coop_team(style, i + 1)
        out[t] = out.get(t, 0) + to_int(str(s), 0)
    return out


def coop_path():
    return os.path.join(os.path.dirname(LEVELS["path"] or os.path.join(MODE_DIR, SETTINGS_FILE)), CO_FILE)


def load_coop(title):
    """title.cfg's coop, then the operator's saved choice (pad_settings.cfg) and the records (after load_levels)."""
    got = parse_coop(title.get("coop", ""))
    if got is None:
        log("title.cfg coop = %s: not off, on, coop or teams; no co-op" % title.get("coop"))
        got = (False, 1)
    COOP["on"], COOP["def"] = got
    COOP.update(style=got[1], game=0, best={2: 0, 3: 0, 4: 0}, path=coop_path(), result=None)
    if not got[0]:
        return
    saved = {}
    if LEVELS["path"] and os.path.isfile(LEVELS["path"]):
        try:
            saved = parse(_read(LEVELS["path"]))
        except Exception:
            pass
    if saved.get("coop") in CO_KEYS:
        COOP["style"] = CO_KEYS.index(saved["coop"])
    if os.path.isfile(COOP["path"]):
        try:
            for ln in _read(COOP["path"]).splitlines():
                w = ln.split()
                if len(w) == 2 and w[0] in ("2", "3", "4") and to_int(w[1], 0) > 0:
                    COOP["best"][int(w[0])] = to_int(w[1], 0)
        except Exception:
            log("co-op: %s cannot be read; no records" % COOP["path"])
    log("co-op: Co-op Play on the settings page (%s by default); now %s; records 2 players %d, 3 players %d, "
        "4 players %d" % (CO_NAMES[COOP["def"]], CO_NAMES[COOP["style"]], COOP["best"][2], COOP["best"][3],
                          COOP["best"][4]))


def save_coop(why):
    text = "".join("%d %d\n" % (k, COOP["best"][k]) for k in (2, 3, 4) if COOP["best"][k] > 0)
    try:
        tmp = COOP["path"] + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.rename(tmp, COOP["path"])
        log("co-op: records saved to %s (%s)" % (COOP["path"], why))
    except Exception as e:
        log("co-op: records NOT saved to %s: %s" % (COOP["path"], e))


# ---- PAD-2496: the awards that end a co-op or teams game, the characters its players pick, and a handicap level's
# change to the game's own ball save.  tools/jjp_emu/mkjjpmodes.py has the words and sums (AWARDS, ABILITIES, award_won);
# every runtime works them out the same way.  title.cfg: awards, characters, character1 .. character8, and
# character_buttons (left, right, pick), which the build writes from the port.
AW_WORDS = (("points", "MOST POINTS"), ("mode_points", "MOST CUSTOM MODE POINTS"), ("modes_won", "MOST MODES WON"),
            ("modes_started", "MOST MODES STARTED"), ("longest_ball", "LONGEST BALL (SEC)"))
AW_ON = ("points", "modes_won", "modes_started", "longest_ball")
AW_SECONDS = 3.5
CH_ABILITIES = ("none", "more_time", "fewer_shots", "double_points", "mode_save", "ball_save")
CH_TIME, CH_COUNT, CH_POINTS, CH_SAVE, CH_SECONDS, CH_MAX = 125, 75, 2, 10, 20, 8
CH_DEFAULT = (("THE CLOCK", "more_time", "Modes last longer"), ("THE ACE", "fewer_shots", "Modes need fewer shots"),
              ("THE STAR", "double_points", "Modes score double"), ("THE GUARD", "ball_save", "Longer ball save"))
CARDS = {"awards": [], "chars": [], "buttons": [], "pick": [-1] * 4, "queue": []}
CARDS.update(("n_" + k, [0] * 4) for k in ("mode_points", "modes_won", "modes_started", "longest_ball"))


def parse_awards(v):
    """[(key, words)]; None when it cannot be read."""
    w = " ".join(str(v or "").split())
    if w.lower() in ("", "off", "no"):
        return []
    names = dict(AW_WORDS)
    if w.lower() in ("on", "yes"):
        return [(k, names[k]) for k in AW_ON]
    out = []
    for part in w.split(","):
        k, _c, words = part.partition(":")
        k, words = k.strip().lower(), words.strip().upper()
        if k not in names:
            return None
        out.append((k, words[:27] or names[k]))
    return out


def parse_character(v):
    """(name, ability, line), or None for none."""
    got = [" ".join(x.split()) for x in str(v or "").split("|")] + ["", ""]
    ability = got[1].lower() or "none"
    return (got[0].upper(), ability, got[2]) if got[0] and ability in CH_ABILITIES else None


def load_cards(title):
    """The awards and characters title.cfg asks for: they need its Co-op Play row."""
    aw, chars = parse_awards(title.get("awards", "")), []
    if aw is None:
        log("title.cfg awards = %s: not a list of awards; none" % title.get("awards"))
    if str(title.get("characters", "") or "").strip().lower() in ("on", "yes"):
        chars = [c for c in (parse_character(title.get("character%d" % n, "")) for n in range(1, CH_MAX + 1)) if c]
        chars = chars or list(CH_DEFAULT)
    on = COOP["on"]
    CARDS.update(awards=(aw or []) if on else [], chars=chars if on else [])
    cards_new()
    if CARDS["awards"] or chars:
        log("co-op: %d award(s), %d character(s)%s" % (len(CARDS["awards"]), len(CARDS["chars"]),
                                                      "" if on else " - the co-op row is off, so none show"))


def cards_new():
    """A new game: nobody has picked, nothing is counted, no award waits to show."""
    CARDS.update(pick=[-1] * 4, queue=[])
    for k in ("mode_points", "modes_won", "modes_started", "longest_ball"):
        CARDS["n_" + k] = [0] * 4


def cards_count(key, p, n=1):
    """n more of an award's count for player index p in a co-op or teams game (the longest ball: the longest)."""
    if COOP["game"] and 0 <= p < 4:
        c = CARDS["n_" + key]
        c[p] = max(c[p], int(n)) if key == "longest_ball" else c[p] + int(n)


def award_won(counts):
    """(who, the count) of an award: PLAYER 2, PLAYERS 1+3, ALL PLAYERS; None when nobody has any."""
    best = max(counts or [0])
    if best <= 0:
        return None
    who = [i for i, n in enumerate(counts) if n == best]
    return ("ALL PLAYERS" if len(who) == len(counts) else "PLAYER %d" % (who[0] + 1) if len(who) == 1
            else "PLAYERS " + "+".join(str(i + 1) for i in who)), best, who


def award_cards(scores, players):
    """The game's awards, one (title, value, [lines]) a card, for pad_show; [] for one player."""
    n, out = min(4, players), []
    if not COOP["game"] or n < 2:
        return out
    for key, words in CARDS["awards"]:
        got = award_won([to_int(str(s), 0) for s in list(scores)[:n]] if key == "points" else CARDS["n_" + key][:n])
        if got is None:
            log("co-op: award %s: nobody has any" % words)
            continue
        who, best, idx = got
        ch = character_of(idx[0]) if len(idx) == 1 else None
        log("co-op: award %s: %s with %d%s" % (words, who, best, " as %s" % ch[0] if ch else ""))
        out.append((words, who, [commas(best)] + ([ch[0]] if ch else [])))
    return out


def character_of(p):
    """Player index p's (name, ability, line) in this co-op or teams game, or None."""
    i = CARDS["pick"][p] if COOP["game"] and 0 <= p < 4 else -1
    return CARDS["chars"][i] if 0 <= i < len(CARDS["chars"]) else None


def ability_of(p):
    ch = character_of(p)
    return ch[1] if ch else "none"


def character_choices():
    """The characters nobody has yet; all of them once each is taken."""
    free = [i for i in range(len(CARDS["chars"])) if i not in CARDS["pick"]]
    return free or list(range(len(CARDS["chars"])))


def ability_scale(n, ability, count=False):
    """A mode's seconds, or its shots with count, with a character's ability: rounded, at least 1, 0 stays 0."""
    pct = (CH_COUNT if ability == "fewer_shots" else 100) if count else (CH_TIME if ability == "more_time" else 100)
    return n if n <= 0 or pct == 100 else max(1, (n * pct + 50) // 100)


def own_save_change(p):
    """The seconds player index p's handicap level and character add to the game's own ball save (may be minus)."""
    return HC["save"][level_of(p)[0] + 3] + (CH_SAVE if ability_of(p) == "ball_save" else 0)


def coop_result(style, scores, players):
    """The game's end: (title, value, [lines]) to show in attract, or None (one player, or co-op off).  A co-op
    total that beats its team size's best is the new record (and saved)."""
    n = min(4, max(int(players or 0), len([s for s in (scores or [])[:4] if to_int(str(s), 0) > 0])))
    if not style or n < 2:
        return None
    sides = side_scores(style, list(scores or [])[:n])
    if style == 1:
        total = sides.get(1, 0)
        new = total > COOP["best"][n]
        if new:
            COOP["best"][n] = total
            save_coop("a new record")
        log("co-op: game over - %d players, team score %d%s (record %d)" % (n, total, " - NEW CO-OP RECORD" if new
                                                                           else "", COOP["best"][n]))
        return ("CO-OP %d PLAYERS" % n, commas(total),
                ["NEW CO-OP RECORD" if new else "RECORD %s" % commas(COOP["best"][n])])
    a, b = sides.get(1, 0), sides.get(2, 0)
    head = "A TIE" if a == b else "TEAM 1 WINS" if a > b else "TEAM 2 WINS"
    log("teams: game over - team 1 (players 1, 3) %d, team 2 (players 2%s) %d: %s" % (
        a, ", 4" if n >= 4 else "", b, head))
    return (head, "TEAM 1 %s  TEAM 2 %s" % (commas(a), commas(b)),
            ["TEAM 1: PLAYERS 1 AND 3", "TEAM 2: PLAYERS 2 AND 4" if n >= 4 else "TEAM 2: PLAYER 2"])


def coop_banner(style, scores):
    """The ball start's strip: (title, value)."""
    sides = side_scores(style, scores)
    if style == 1:
        return "TEAM SCORE", commas(sides.get(1, 0))
    return "TEAM SCORES", "TEAM 1 %s  TEAM 2 %s" % (commas(sides.get(1, 0)), commas(sides.get(2, 0)))


# ============================================================================ online co-op counts (PAD-2137)
# A mode's `online = <start|shot|won|end> <count> <n> [<switch>]` lines (Stern's PAD-1479 lines; up to 8 a mode) add n
# to one of the game's counts, which the score feed's report carries ("counts"), as tools/jjp_emu/jjpmodes.c on_fire.
ONLINE_WHEN = ("start", "shot", "won", "end")
ONLINE_MAX = 8                  # lines a mode, and counts a game (Stern's FEED_COUNTS)
_ONLINE_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,23}$")


def parse_online(v):
    """One `online` line -> (when, count, n, switch or ""), or None when it cannot be read."""
    w = (v or "").split()
    if len(w) not in (3, 4) or w[0] not in ONLINE_WHEN or not _ONLINE_NAME.match(w[1]):
        return None
    if not re.match(r"^-?\d+$", w[2]) or int(w[2]) == 0 or (len(w) == 4 and w[0] != "shot"):
        return None
    return w[0], w[1], int(w[2]), w[3] if len(w) == 4 else ""


def online_lines(fn, v):
    out = []
    for ln in (v or "").split("\n"):
        if not ln.strip():
            continue
        got = parse_online(ln)
        if got is None:
            log("%s: online = %s: want start, shot, won or end, a count's name (letters, digits, _ - .) and a number "
                "(shot: a switch after it, if only that one) (ignored)" % (fn, ln))
        elif len(out) < ONLINE_MAX:
            out.append(got)
    return out


def _flipper_names(game):
    """The left and right flipper buttons' switch names (Rick and Morty: flipperLwL, flipperLwR)."""
    names = sorted(set(sw.name for sw in _items(game.switches)))

    def pick(side, word):
        for n in ("flipperLw" + side, word + "Flipper", "flipper" + side, "flipper" + word.capitalize()):
            if n in names:
                return n
        for n in names:
            low = n.lower()
            if "flipper" in low and "eos" not in low and "up" not in low and (low.startswith(word) or low.endswith(side.lower())):
                return n
        return None
    return pick("L", "left"), pick("R", "right")


def _in_game(game):
    try:
        return int(getattr(game, "ball", 0) or 0) > 0 and game.current_player() is not None
    except Exception:
        return False


def _entering_initials(game):
    """The game's high score entry is up (procgame.highscore's EntrySequenceManager or its initials mode; a game
    on another framework gives its own answer as _state["initials"])."""
    try:
        if _state.get("initials") is not None:
            return bool(_state["initials"]())
        for m in list(getattr(game.modes, "modes", None) or []):
            if type(m).__module__.startswith("procgame.highscore") or "InitialEntry" in type(m).__name__:
                return True
    except Exception:
        pass
    return False


def make_page(game):
    from procgame.game.advancedmode import AdvancedMode
    return AV.mode_class(game, _page_class(AdvancedMode), "page")(game)


def _page_class(base):
    class PadPage(base):
        """Our settings page: hold both flipper buttons 5 s in attract. Left = next row, right = next value,
        both (or 20 s with no press) = save and close."""

        def __init__(self, game):
            super(PadPage, self).__init__(game=game, priority=PRIORITY + 50, mode_type=getattr(base, "System", 1))
            self.left, self.right = _flipper_names(game)
            self.down, self.held_at, self.open, self.row, self.last = {}, None, False, 0, 0.0
            self.chord, self.opening = False, False
            self.layer = None
            self.co_until, self.co_drawn = 0.0, None        # PAD-2137: co-op's result in attract
            self.pr_held, self.pr_last, self.pr_chord, self.pr_opening = None, 0.0, False, False   # PAD-2132
            self.st_cur, self.st_until, self.st_in, self.shows = None, 0.0, False, ""        # PAD-2367: a score table
            self.st_gap = 0.0
            self.st_begin()
            if not (self.left and self.right):
                log("settings page: no flipper buttons found (left %s, right %s); title.cfg's levels only" % (
                    self.left, self.right))
                if not (COOP["on"] or ac_any()):
                    return
            else:
                for n in (self.left, self.right):
                    self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.page_down)
                    self.add_switch_handler(name=n, event_type="inactive", delay=None, handler=self.page_up)
            q = getattr(game, "modes", None)
            if q is not None and self not in q:
                try:
                    q.add(self)
                except Exception:
                    log("settings page: the game would not take it: %s" % traceback.format_exc())
            if self.left and self.right:
                log("settings page ready: hold %s and %s for %d s in attract" % (self.left, self.right, PAGE_HOLD))

        def evt_ball_ending(self, args=None):
            if ACCESS["sp_on"]:
                ac_ball_end(self.game)                      # PAD-2138: said in the page's tick

        def evt_tilt_ball_ending(self):
            if ACCESS["sp_on"]:
                ac_ball_end(self.game)

        def page_down(self, sw):
            self.down[sw.name] = True
            PRACTICE["flip_at"] = time.time()                 # PAD-2132: the auto quit counts from the last press
            if self.down.get(self.left) and self.down.get(self.right):
                self.chord = True
                if PRACTICE["open"]:
                    self.pr_chord = True
            return True if self.open else None

        def page_up(self, sw):
            self.down[sw.name] = False
            PRACTICE["flip_at"] = time.time()
            if PRACTICE["open"] and not self.open:
                return self.pr_release(sw)
            if not self.open:
                return None
            self.last = time.time()
            if self.chord or self.opening:
                if not (self.down.get(self.left) or self.down.get(self.right)):
                    if self.opening:
                        self.opening = False
                    else:
                        self.close("both flippers")
                    self.chord = False
                return True
            rows = page_rows()
            if sw.name == self.left:
                self.row = (self.row + 1) % len(rows)
            else:
                label, values, i, put = rows[self.row]
                put((i + 1) % len(values))
                log("settings page: %s = %s" % (label, page_rows()[self.row][1][page_rows()[self.row][2]]))
            self.draw()
            return True

        def mode_tick(self):
            try:
                now = time.time()
                qh_tick(self.game, now)                     # PAD-2488
                if COOP["on"] and not self.open:
                    self.co_tick(now)
                if PRACTICE["on"] or ty_open():
                    self.pr_tick(now)                       # PAD-2132
                if TYPES["tables"]:
                    self.st_tick(now)                       # PAD-2367
                if ac_any():
                    ac_tick(now, self)                      # PAD-2138
                if self.open:
                    if _in_game(self.game):
                        self.close("a game started")        # PAD-2367: else it covers the whole game
                    elif now - self.last >= PAGE_IDLE and not (self.down.get(self.left) or self.down.get(self.right)):
                        self.close("%d s with no press" % PAGE_IDLE)
                    return
                if self.left and self.down.get(self.left) and self.down.get(self.right) and not _in_game(self.game):
                    if self.held_at is None:
                        self.held_at = now
                    elif now - self.held_at >= PAGE_HOLD and page_rows():      # PAD-2367: game types alone have no row
                        self.page_open()
                else:
                    self.held_at = None
            except Exception:
                log("settings page: %s" % traceback.format_exc())

        def co_tick(self, now):
            """PAD-2137: a co-op or teams game's result, CO_RESULT seconds once the game is back in attract."""
            card = self.co_drawn is not None and now >= self.co_until and CARDS["queue"]      # PAD-2496: the next award
            if (COOP.get("result") is not None or card) and not _in_game(self.game) and not _entering_initials(self.game):
                if COOP.get("result") is not None:
                    (res, COOP["result"]), secs = (COOP["result"], None), CO_RESULT
                else:
                    res, secs = CARDS["queue"].pop(0), AW_SECONDS
                self.co_until, self.co_drawn = now + secs, res
                log("co-op: in attract for %.3g s - %s, %s, %s" % (secs, res[0], res[1], " / ".join(res[2])))
                try:
                    self.pad_show(res[0], res[1], [(t, 0xffd040 if k == 0 else 0xffffff)
                                                   for k, t in enumerate(res[2])])
                except Exception:
                    log("co-op: drawing the result failed: %s" % traceback.format_exc())
            elif self.co_drawn is not None and (now >= self.co_until or _in_game(self.game)):
                self.co_drawn, CARDS["queue"] = None, []
                self.pad_clear()

        # ------------------------------------------------------------ our screens in attract
        #: the settings page's help lines, and the practice menu's
        PAGE_HELP = ("LEFT FLIPPER: NEXT  RIGHT FLIPPER: CHANGE", "BOTH FLIPPERS: SAVE AND CLOSE")
        PR_HELP = ("FLIPPERS: CHOOSE   START: PLAY",)
        PR_HELP_FOLDERS = ("FLIPPERS: CHOOSE   BOTH: OPEN   START: PLAY",)
        ST_HELP = "FLIPPERS: CHOOSE   BOTH: TAKE IT"
        GT_HINT = "FLIPPERS TO CHOOSE - START TO PLAY"

        def pad_show(self, title, value, lines, look=None, hint=""):
            """A title, a value under it and up to a few (text, colour) lines, on black over the game's attract, or in
            *look*'s colours and places with *hint* where a mode's seconds go (PAD-2367).
            A game on another framework draws its own way (PAD-2357)."""
            fake = {"cfg": look or {"panel_color": "000000"}, "total": 0, "title": title, "hint": hint}
            self.shows = ""
            scr = (True, value, dict(enumerate(lines)))
            tcp = unity_client(self.game)
            if tcp is not None:
                unity_panel(tcp, fake, -1, scr)
            else:
                self.layer = panel_layer(self.game, fake, -1, scr)

        def pad_clear(self):
            self.layer = None
            tcp = unity_client(self.game)
            if tcp is not None:
                unity_clear(tcp)

        # ------------------------------------------------------------ practice menu (PAD-2132)
        def pr_tick(self, now):
            P = PRACTICE
            rt = _state.get("runtime")
            if rt is None:
                return
            if not ((pr_active() or ty_open()) and self.left):
                if P["open"]:
                    self.pr_close("Practice Mode is Off")
                return
            busy = self.open or _in_game(self.game) or getattr(rt, "pad_video", None) is not None
            if busy:
                if P["open"]:
                    if _in_game(self.game):
                        P["armed"] = P["menu"].chosen()        # the game's start may come before its message
                    self.pr_close("the settings page opened" if self.open else
                                  "a game started" if _in_game(self.game) else "a video")
                self.pr_held = None
                return
            if P["again_at"] > 0 and now >= P["again_at"]:
                P["again_at"], P["game"] = 0.0, None
                self.pr_open(rt, P["again"], "the practice game is over - Start plays it again")
                return
            if TYPES["new"]:                    # PAD-2367: the flippers pick a player's initials
                self.pr_held = None
                return
            l, r = self.down.get(self.left), self.down.get(self.right)
            if not P["open"]:
                if l and r:
                    if self.pr_held is None:
                        self.pr_held = now
                    elif now - self.pr_held >= PR_HOLD:
                        self.pr_held = None
                        self.pr_opening = True
                        self.pr_open(rt, None, "both flippers held")
                else:
                    self.pr_held = None
                return
            if now - self.pr_last >= P["idle"] and not (l or r):
                P["menu"].sel = 0
                self.pr_close("%d s with no press" % P["idle"])
            elif self.pr_left() != P["left"]:
                self.pr_draw(rt)

        def pr_left(self):
            return max(0, int(-(-(PRACTICE["idle"] - (time.time() - self.pr_last)) // 1)))

        def pr_open(self, rt, on, why):
            P = PRACTICE
            pr_lay_out(rt.pad_modes)
            if on is not None:
                P["menu"].go_to(on, "game" if on.get("own") else "mode")
            P["open"], P["armed"] = True, None
            self.pr_last, self.pr_chord = time.time(), False
            n = [i["kind"] for i in P["menu"].items]
            log("practice: menu OPEN (%s), %d of ours, %d of the game's: %s" % (
                why, n.count("mode") + n.count("type"), n.count("game"), self.pr_name(rt)))
            self.pr_draw(rt)

        def pr_close(self, why):
            PRACTICE["open"] = self.pr_chord = self.pr_opening = False
            try:
                self.pad_clear()
            except Exception:
                pass
            log("practice: menu closed (%s)" % why)

        def pr_name(self, rt):
            menu = PRACTICE["menu"]
            return menu.label(menu.sel)

        def pr_release(self, sw):
            """A flipper let go while the menu is up: right = next, left = previous; not the opening hold or a chord."""
            rt = _state.get("runtime")
            self.pr_last = time.time()
            menu = PRACTICE["menu"]
            if rt is None or menu is None:
                return None
            if self.pr_chord or self.pr_opening:
                if not (self.down.get(self.left) or self.down.get(self.right)):
                    folder = not self.pr_opening and menu.folders()     # both let go: into a folder, or back out
                    self.pr_opening = self.pr_chord = False
                    if folder:
                        menu.both()
                        log("practice: both flippers: %s, on %s" % (menu.heading(), self.pr_name(rt)))
                        self.pr_draw(rt)
                return None
            menu.move(1 if sw.name == self.right else -1)
            log("practice: %s" % self.pr_name(rt))
            self.pr_draw(rt)
            return None

        def pr_draw(self, rt):
            menu = PRACTICE["menu"]
            PRACTICE["left"] = self.pr_left()
            text = list(self.PR_HELP_FOLDERS if menu.folders() else self.PR_HELP)
            text[-1] += "   %d" % PRACTICE["left"]
            try:
                head = "%s  (%d of %d)" % (menu.heading(), menu.sel + 1, menu.count())
                if ty_open():                              # PAD-2367
                    hint = gt_text("game_type_hint", " - ".join(self.PR_HELP_FOLDERS) if menu.folders() else self.GT_HINT)
                    self.pad_show(head, self.pr_name(rt), [], TYPES["look"],
                                  "" if hint.lower() == "none" else "%s   %d" % (hint, PRACTICE["left"]))
                    if gt_text("game_type_picture"):
                        self.layer = self.pad_under(self.layer, TYPES["dir"], gt_text("game_type_picture"),
                                                    gt_text("game_type_picture_at"))
                    return
                self.pad_show(head, self.pr_name(rt), [(t, 0xffffff) for t in text])
            except Exception:
                log("practice: drawing failed: %s" % traceback.format_exc())

        # ------------------------------------------------------------ score tables (PAD-2367)
        def st_begin(self):
            self.st_typed, self.st_at, self.st_last = "", 0, time.time()
            self.st_l = self.st_r = self.st_drawn = None
            self.st_both, self.st_step = False, 0.0

        def st_enter(self, why):
            """The first player's places go into their tables, as typed so far."""
            new = TYPES["new"].pop(0)
            who = self.st_typed.strip() or "---"
            for t, total, _i in new["at"]:
                i = st_put(t["rows"], total, who, t["places"])
                if i >= 0:
                    t["lit"] = i
                    log('score table: player %d\'s %d entered as "%s": place %d of "%s" (%s)' % (
                        new["p"] + 1, total, who, i + 1, t["m"]["name"], why))
                    st_save(t)
            self.st_begin()
            if not TYPES["new"]:
                self.st_lit()

        def st_lit(self):
            """The next table with a new place, once, with that place lit -> whether there was one."""
            for t in TYPES["tables"]:
                if t["lit"] >= 0:
                    i, t["lit"] = t["lit"], -1
                    self.st_show(t, i)
                    return True
            return False

        def st_game_start(self):
            while TYPES["new"]:                 # Start was pressed before the initials were in: kept as they are
                self.st_enter("a new game started")
            for t in TYPES["tables"]:
                t["lit"] = -1
            self.st_hide()

        def st_up(self):
            return bool(TYPES["new"]) or self.st_cur is not None or any(t["lit"] >= 0 for t in TYPES["tables"])

        def st_show(self, t, lit):
            if not t["rows"]:
                return
            self.st_cur, self.st_until = t, time.time() + t["secs"]
            log('score table: "%s" shown (%d places)' % (t["m"]["name"], len(t["rows"])))
            try:
                self.pad_table(t, lit)
                self.shows = "table"
            except Exception:
                log("score table: drawing failed: %s" % traceback.format_exc())

        def st_hide(self):
            if self.st_cur is not None:
                self.st_cur["next"] = time.time() + self.st_cur["every"]
                self.st_gap = time.time() + min(ST_FIRST, self.st_cur["every"])     # the game's own attract, between two
                self.st_cur = None
            if self.shows:                      # not when another screen of ours has taken its place
                self.pad_clear()
                self.shows = ""

        def st_tick(self, now):
            rt = _state.get("runtime")
            g = self.game
            free = not (self.open or PRACTICE["open"] or _in_game(g) or self.co_drawn is not None
                        or COOP.get("result") is not None or getattr(rt, "pad_video", None) is not None
                        or _service_on(g) or _entering_initials(g))
            if not free:
                self.st_hide()
                self.st_in = self.st_in and not _in_game(g)
                self.st_drawn, self.st_last = None, now
                return
            if not self.st_in:
                self.st_in = True
                for t in TYPES["tables"]:
                    t["next"] = now + ST_FIRST
            at = _state.get("attract")
            if TYPES["new"]:
                if at is not None:
                    at.stop("a player's initials")
                self.st_pick(now)
                return
            if self.st_cur is not None:
                if now >= self.st_until:
                    self.st_hide()
                return
            if any(t["lit"] >= 0 for t in TYPES["tables"]):
                if at is not None:
                    at.stop("a score table with a new place")
                self.st_lit()
                return
            if (at is not None and at.cur >= 0) or st_attract_off() or now < self.st_gap:
                return
            for t in sorted(TYPES["tables"], key=lambda t: t["next"]):      # the one that has waited longest
                if now >= t["next"]:
                    t["next"] = now + t["every"]
                    self.st_show(t, -1)
                    if self.st_cur is not None:
                        return

        def st_pick(self, now):
            """The initials: left and right flipper step through the letters, both together take one."""
            l, r, step = bool(self.down.get(self.left)), bool(self.down.get(self.right)), 0
            if l and r:
                self.st_both = True
            if (l and self.st_l is None) or (r and self.st_r is None):
                self.st_last, self.st_step = now, now + ST_REPEAT
            elif not self.st_both and l != r and now >= self.st_step:
                self.st_step, self.st_last, step = now + ST_RUN, now, 1 if r else -1
            if not l and not r and (self.st_l is not None or self.st_r is not None):
                if self.st_both:
                    self.st_both = False
                    c = ST_LETTERS[self.st_at]
                    self.st_typed = self.st_typed[:-1] if c == "<" else self.st_typed + c
                    if len(self.st_typed) >= 3:
                        self.st_enter("all three letters")
                        return
                elif now - max(self.st_l or 0.0, self.st_r or 0.0) < ST_REPEAT:
                    step = 1 if self.st_r is not None else -1
            self.st_l = (now if self.st_l is None else self.st_l) if l else None
            self.st_r = (now if self.st_r is None else self.st_r) if r else None
            self.st_at = (self.st_at + step) % len(ST_LETTERS)
            if now - self.st_last >= ST_IDLE:
                self.st_enter("%d s with no press" % ST_IDLE)
                return
            p, (t, total, i) = TYPES["new"][0]["p"], TYPES["new"][0]["at"][0]
            c = ST_LETTERS[self.st_at]
            key = (p, total, self.st_typed, c)
            if key == self.st_drawn:
                return
            self.st_drawn = key
            out = list(self.st_typed) + ["[%s]" % ("_" if c == " " else c)]
            out += ["-"] * (3 - len(out))
            look = dict((k, v) for k, v in t["m"]["cfg"].items() if k in (
                "panel_color", "title_color", "value_color", "timer_color", "font_title", "font_value", "font_timer"))
            try:
                self.pad_show("PLAYER %d - PLACE %d" % (p + 1, i + 1), "  ".join(out), [], look, self.ST_HELP)
                self.shows = "initials"
            except Exception:
                log("score table: drawing failed: %s" % traceback.format_exc())

        def pad_under(self, layer, d, pic, at):
            """*layer* over a picture of the mode folder in its box, or *layer* alone."""
            if not (pic or "").strip():
                return layer
            dmd = AV.dmd_of(self.game)
            W, H = _display_size(self.game)
            key = (pic, at)
            if key not in TYPES["pics"]:
                TYPES["pics"][key] = None
                try:
                    f = dmd.Animation().load(os.path.join(d, pic.strip())).frames[0]
                    TYPES["pics"][key] = _state["runtime"]._pad_place(
                        dmd, dmd.FrameLayer(opaque=False, frame=f), box(at or "0 0 100 100"), W, H, f.width, f.height, frame=f)
                except Exception:
                    log("picture %s failed: %s" % (pic, traceback.format_exc()))
            under = TYPES["pics"][key]
            return layer if under is None else dmd.GroupedLayer(W, H, [under, layer], opaque=False)

        def pad_table(self, t, lit):
            c = t["m"]["cfg"]
            self.layer = self.pad_under(table_layer(self.game, t, lit), t["m"].get("dir") or TYPES["dir"],
                                        c.get("score_table_picture"), c.get("score_table_picture_at"))

        def page_open(self):
            if PRACTICE["open"]:
                self.pr_close("the settings page opened")
            self.open, self.opening, self.row, self.last, self.held_at = True, True, 0, time.time(), None
            self.co_drawn = None
            log("settings page: OPEN")
            self.draw()

        def close(self, why):
            self.open, self.chord, self.opening = False, False, False
            try:
                save_levels()
                saved = "saved to %s" % LEVELS["path"]
            except Exception as e:
                saved = "NOT saved (%s)" % e
            log("settings page: CLOSED (%s), %s: handicap %s, difficulty %s%s" % (
                why, saved, " ".join("%+d" % x for x in LEVELS["hc"]) if LEVELS["hc_on"] else "off",
                DF_NAMES[LEVELS["df"]] if LEVELS["df_on"] else "off",
                (", co-op play %s" % CO_NAMES[COOP["style"]]) if COOP["on"] else "")
                + ((", prolonged competition %s" % CP_NAMES[COMP["row"]]) if COMP["on"] else "")
                + ((", inactivity pauses timers %s" % IP_NAMES[IDLE["row"]]) if IDLE["on"] else "")
                + ((", quiet hours %s" % QH_NAMES[QUIET["row"]]) if QUIET["on"] else "")
                + ((", music mode %d (%s)" % (SND["mode"], SND["cfg"]["names"][SND["mode"] - 1])) if snd_rows_on() else "")
                + ((", theme %d (%s)" % (TH["at"], TH["names"][TH["at"] - 1])) if th_rows_on() else ""))
            self.pad_clear()

        def draw(self):
            rows = page_rows()
            label, values, i, _put = rows[self.row]
            try:
                tip = setting_help(label)                       # PAD-2367: a mode's own row says what it does
                self.pad_show("%s  (%d of %d)" % (label.upper(), self.row + 1, len(rows)), values[i],
                              [(t, 0xffffff) for t in ((tip.upper(),) if tip else ()) + tuple(self.PAGE_HELP)])
            except Exception:
                log("settings page: drawing failed: %s" % traceback.format_exc())
    return PadPage

# ============================================================================ attract items (PAD-2136)
# tools/jjp_emu/jjp_attract.c is the reference; every runtime plays them the same way.  title.cfg:
#   attract_item = <picture or clip of the mode folder> [seconds]   (a picture 6 s, a clip to its end)
#   attract_item = text [seconds] <line>|<line>                      (up to 6 lines, 6 s)
#   attract_every = <seconds>                                        (the game's own attract between rounds, 60)
# Up to 16 items, a round of them in order, full screen on black over the game's attract.  A flipper button,
# the game leaving attract (a game, the service menu) or the settings page takes the one up down.
AT_MAX, AT_LINES, AT_LINE_CHARS = 16, 6, 63
AT_CLIPS = ("mp4",)


def load_attract(title, d):
    """{items: [{kind 0 picture / 1 clip / 2 text, file, lines, secs}], every, font, color} from title.cfg."""
    ev = (title.get("attract_every") or "").strip()
    at = {"items": [], "every": 60 if not ev else min(3600, max(5, to_int(ev, 5))),
          "font": title.get("font_title", ""), "color": title.get("title_color", ""), "dir": d}
    for v in (title.get("attract_item") or "").split("\n"):
        v = v.strip()
        if not v:
            continue
        if len(at["items"]) >= AT_MAX:
            log("title.cfg: more than %d attract_item lines; %s left out" % (AT_MAX, v))
            continue
        w, _sp, rest = v.partition(" ")
        rest = rest.strip()
        it = {"kind": 0, "file": "", "lines": [], "secs": 0.0}
        if w == "text":
            first, _sp, after = rest.partition(" ")
            secs = 0
            if re.match(r"^\d+$", first):
                secs, rest = int(first), after.strip()
            if not rest:
                log("title.cfg: attract_item text with no words: left out")
                continue
            it.update(kind=2, secs=float(secs) if secs > 0 else 6.0,
                      lines=[x.strip()[:AT_LINE_CHARS] for x in rest.split("|")][:AT_LINES])
        else:
            try:
                secs = max(0.0, float(rest)) if rest else 0.0
            except ValueError:
                secs = 0.0
            kind = 1 if w.rsplit(".", 1)[-1].lower() in AT_CLIPS else 0
            it.update(kind=kind, file=w, secs=secs if secs > 0 or kind else 6.0)
            if not os.path.isfile(os.path.join(d, w)):
                log("attract item %d: no %s in the mode folder; left out" % (len(at["items"]) + 1, w))
                it["bad"] = True
        at["items"].append(it)
    return at


def _fit_layer(dmd, inner, w, h):
    """inner's frames shown at w x h, the way a picture's frame is (Frame.scale(None, w, h)).  A clip's frames can
    say the clip's size while the decoder has already drawn them at the screen's (the SDL2 builds), so the drawn
    size is taken from the frame's surface; procgame's own ScaledLayer would crop such a frame and blow it up."""
    if hasattr(dmd, "fit_layer"):               # apiav: the player scales it
        return dmd.fit_layer(inner, w, h)

    class FitLayer(dmd.Layer):
        def __init__(self):
            dmd.Layer.__init__(self, False)
            self.inner, self.fw, self.fh, self.said = inner, w, h, False

        def next_frame(self):
            f = self.inner.next_frame()
            if f is None:
                return None
            size = getattr(getattr(f, "pySurface", None), "size", None)
            if size and tuple(size) != (f.width, f.height):
                if not self.said:
                    log("clip: its frames come %dx%d, drawn at %dx%d" % (f.width, f.height, size[0], size[1]))
                    self.said = True
                f.width, f.height = int(size[0]), int(size[1])    # before any copy: a copy takes only that much
            if (f.width, f.height) != (self.fw, self.fh):
                f = f.copy()
                f.scale(None, self.fw, self.fh)
            return f
    return FitLayer()


def _service_on(game):
    """The game's service menu is up (SkeletonGame's ServiceMode, or a mode of the game's named so)."""
    try:
        return any("service" in type(m).__name__.lower() for m in game.modes.modes)
    except Exception:
        return False


def make_attract(game, at):
    from procgame.game.advancedmode import AdvancedMode
    return AV.mode_class(game, _attract_class(AdvancedMode), "attract")(game, at)


def _attract_class(base):
    class PadAttract(base):
        """The owner's attract items, a round every attract_every seconds of the game's attract."""

        def __init__(self, game, at):
            super(PadAttract, self).__init__(game=game, priority=PRIORITY + 40, mode_type=getattr(base, "System", 1))
            self.at, self.items, self.every = at, at["items"], float(at["every"])
            self.cur, self.inside, self.next_at, self.until, self.clip = -1, False, 0.0, 0.0, None
            self.layer = None
            self.left, self.right = _flipper_names(game)
            for n in (self.left, self.right):
                if n:
                    self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.flipper)
            q = getattr(game, "modes", None)
            if q is not None and self not in q:
                q.add(self)
            log("attract items: %d, a round every %d s of the game's attract%s" % (
                len(self.items), int(self.every), "; a flipper button takes one down" if self.left or self.right else ""))

        def flipper(self, sw):
            if self.cur >= 0:
                self.stop("a flipper button")
                self.next_at = time.time() + self.every
            return None

        def stop(self, why):
            if self.cur < 0:
                return
            log("attract item %d down: %s" % (self.cur + 1, why))
            self.cur, self.layer, self.clip = -1, None, None

        def begin(self, i, t):
            it = self.items[i]
            if it.get("bad"):
                return False
            if "week" in it:                            # PAD-2629
                it["lines"] = _state["boards"].weeks.card(it["week"])
                if not it["lines"]:
                    return False
            try:
                self.layer = self.make_layer(it)
            except Exception:
                log("attract item %d: %s; left out" % (i + 1, traceback.format_exc().strip().splitlines()[-1]))
                it["bad"] = True
                self.layer = self.clip = None
                return False
            if self.layer is None:
                it["bad"] = True
                return False
            self.cur = i
            self.until = t + (it["secs"] if it["secs"] > 0 else 600.0)     # a clip with no seconds: its end, at most 10 min
            log("attract item %d up: %s for %s" % (i + 1, ("text card " + it["lines"][0]) if it["kind"] == 2 else
                                                   it["file"], "its seconds" if it["secs"] > 0 else "its length"))
            return True

        def make_layer(self, it):
            dmd = AV.dmd_of(self.game)
            W, H = _display_size(self.game)
            black = dmd.Frame(W, H)
            black.fill_rect(0, 0, W, H, (0, 0, 0, 255))          # the game's attract never shows through
            path = os.path.join(self.at["dir"], it["file"])
            if it["kind"] == 2:
                n = len(it["lines"])
                lh = H * 0.8 / max(3, n)
                y = (H - lh * n) / 2.0
                f = _font(self.game, self.at["font"])
                c = colour(self.at["color"])
                for k, text in enumerate(it["lines"]):
                    if f is None or not text:
                        continue
                    size, (tw, th) = _fit(f, text, int(W * 0.88), int(lh * 0.76 * 0.78))
                    f.draw(black, text, int((W - tw) / 2), int(y + k * lh + (lh - th) / 2), c[:3], None, font_size=size)
                return dmd.FrameLayer(opaque=True, frame=black)
            if it["kind"] == 1:
                v = PV.movie(dmd, path, log=log)
                self.clip = v
                top = self.place(dmd, v, W, H, v.get_width(), v.get_height())
            else:
                fr = dmd.Animation().load(path).frames[0]
                top = self.place(dmd, dmd.FrameLayer(opaque=False, frame=fr), W, H, fr.width, fr.height, frame=fr)
            return dmd.GroupedLayer(W, H, [dmd.FrameLayer(opaque=True, frame=black), top], opaque=True)

        def place(self, dmd, layer, W, H, w, h, frame=None):
            w, h = max(1, int(w or W)), max(1, int(h or H))
            k = min(float(W) / w, float(H) / h)
            nw, nh = max(1, int(w * k)), max(1, int(h * k))
            if frame is not None:
                if (nw, nh) != (w, h):
                    frame.scale(None, nw, nh)
            else:
                layer = _fit_layer(dmd, layer, nw, nh)     # a clip: always, its frames may not be the size they say
            layer.set_target_position((W - nw) // 2, (H - nh) // 2)
            return layer

        def clip_over(self):
            v = self.clip
            if v is None:
                return False
            n = getattr(v, "frame_count", None) or getattr(getattr(v, "movie", None), "frame_count", None)
            fp = getattr(v, "frame_pointer", None)
            return bool(n) and fp is not None and fp >= int(n) - 1

        def mode_tick(self):
            try:
                self.tick(time.time())
            except Exception:
                log("attract items: %s" % traceback.format_exc())

        def tick(self, t):
            page = _state.get("page")
            page_open = page is not None and getattr(page, "open", False)
            if self.cur < 0 and page is not None and (PRACTICE["open"] or page.st_up()):
                return                                  # PAD-2367: the menu, a player's initials or a score table is up
            if _in_game(self.game) or _service_on(self.game) or page_open:
                if self.cur >= 0:
                    self.stop("the settings page opened" if page_open else
                              "the service menu opened" if _service_on(self.game) else "the game left attract")
                self.inside = False
                return
            if not self.inside:
                self.inside, self.next_at = True, t + self.every
            if self.cur >= 0:
                ended = self.items[self.cur]["kind"] == 1 and self.clip_over()
                if t < self.until and not ended:
                    return
                nxt = self.cur + 1
                self.stop("the clip ended" if ended else "its time")
                while nxt < len(self.items):
                    if self.begin(nxt, t):
                        return
                    nxt += 1
                self.next_at = t + self.every
                return
            if t < self.next_at:
                return
            for i in range(len(self.items)):
                if self.begin(i, t):
                    return
            self.next_at = t + self.every
    return PadAttract


# ============================================================================ the mode files
#: keys a mode file may give on several lines (PAD-1508), newline-joined as mkjjpmodes.py reads them
REPEATABLE = {"shot_points": 8, "start_also": 3, "sound_at": 8, "penalty": 8, "attract_item": 16, "online": 8, "practice_row": 128, "practice_game": 64,
              "progress": 32, "setting": 16, "sound_by_mode": 16}   # online: PAD-2137; progress, setting: PAD-2367; the last: PAD-2492


def parse(text, into=None):
    d = dict(into or {})
    seen = set()
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s[0] in "#;" or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip()
        if " #" in v:
            v = v[:v.index(" #")].strip()
        if k in REPEATABLE and k in d and (k in seen or into is not None):
            lines = d[k].split("\n")
            if len(lines) < REPEATABLE[k]:
                d[k] = d[k] + "\n" + v
        else:
            d[k] = v
        seen.add(k)
    return d


def to_int(s, default=0):
    s = (s or "").replace(",", "").replace("_", "").strip()
    try:
        return int(s)
    except ValueError:
        return default


def _read(path):
    with open(path) as f:
        return f.read()


def load_modes(game, d):
    """[mode dict] from the folder, as the check (mkspkmodes.py) reads it; ([], {}) when off."""
    if not os.path.isdir(d):
        log("no mode folder %s: no custom modes" % d)
        return [], {}
    if os.path.exists(os.path.join(d, "off")):
        log("%s/off is there: custom modes are off" % d)
        return [], {}
    title = parse(_read(os.path.join(d, "title.cfg"))) if os.path.isfile(os.path.join(d, "title.cfg")) else {}
    out = []
    for fn in sorted(f for f in os.listdir(d) if f.endswith(".mode")):
        cfg = parse(_read(os.path.join(d, fn)), into=title)   # a title.cfg line and the mode's add up
        m = {
            "file": fn, "cfg": cfg, "name": cfg.get("name") or fn[:-5],
            "start": switches(game, fn, "start", cfg.get("start", "")),
            "shots": switches(game, fn, "shots", cfg.get("shots", "")),
            "start_count": max(1, to_int(cfg.get("start_count"), 1)),
            "points": to_int(cfg.get("points"), 1000000),
            "seconds": to_int(cfg.get("seconds"), 20),
            "complete": to_int(cfg.get("complete"), 0),
            "complete_points": to_int(cfg.get("complete_points"), 0),
            "hits": 0, "running": False, "made": 0, "total": 0, "left": 0.0,
        }
        m["title"] = cfg.get("title") or m["name"]
        start_rules(game, fn, m, cfg)
        spike2_rules(game, fn, m, cfg)
        m["dir"] = d
        wizard_rules(fn, m, cfg)                         # PAD-2367
        lamps_coils_balls(game, fn, m, cfg)
        # PAD-2130: the values as written; each start scales them for the player up
        m["base"] = dict((k, m[k]) for k in ("seconds", "complete", "ball_save", "mb_save", "start_count"))
        m["hc_off"] = (cfg.get("use_handicap") or "yes").strip().lower() == "no"
        m["online"] = online_lines(fn, cfg.get("online", ""))      # PAD-2137
        if cfg.get("video_mode"):            # PAD-1675: a video mode (padvideo_proc.py)
            m["vmode"] = PV.read_files(d, cfg["video_mode"])
            m["cooldown"] = max(int(m.get("cooldown") or 0), 5)
            v = m["vmode"]
            log("%s: FAIL - video mode %s: %s" % (fn, v["slug"], v["err"]) if v["err"] else
                "%s: video mode %s (%s): %d picture sheet(s), %d sound(s), %d clip(s); buttons %s" % (
                    fn, v["slug"], v["title"], len(v["pics"]), len(v["sounds"]), len(v["clips"]),
                    " ".join(b or "-" for b in v["buttons"])))
        m["title0"], m["music0"] = m["title"], m.get("music")
        blk = os.path.join(d, fn[:-5] + ".blk")
        if os.path.isfile(blk):              # PAD-2039: a mode made of blocks
            try:
                m["blocks"] = PBK.load(blk, m["name"])
                b = m["blocks"]
                log("%s: blocks, %d script(s), %d variable(s), %d timer(s), %d file(s)" % (
                    fn, len(b.scripts), len(b.kept), b.ntimers, len(b.files)))
            except Exception as e:
                log("%s: FAIL - its blocks %s cannot be read: %s" % (fn, os.path.basename(blk), e))
        code = os.path.basename((cfg.get("code") or "").strip())
        if code and m.get("blocks") is None:      # PAD-2495: a mode with code of its own, over an empty program
            try:
                m["code_run"] = CODE.Code(os.path.join(d, code + ".py"), m, log)
                m["blocks"] = PBK.Program("", m["name"])
                log("%s: code %s.py: %s" % (fn, code, " ".join(m["code_run"].has) or "no function this runtime calls"))
            except (Exception, SystemExit) as e:
                m.pop("code_run", None)
                log("%s: FAIL - its code %s.py cannot be read: %s: %s; the mode plays by its form" % (
                    fn, code, type(e).__name__, e))
        out.append(m)
        log('mode %s "%s": start %s x%d, shots %s, %d points, %s, complete %d (+%d)' % (
            fn, m["name"], " ".join(m["start"]) or "-", m["start_count"], " ".join(m["shots"]) or "-",
            m["points"], ("%d s" % m["seconds"]) if m["seconds"] > 0 else "until the ball ends",
            m["complete"], m["complete_points"]))
    names = {m["name"].lower(): m for m in out}
    for m in out:
        if m["inside"]:
            m["inside_mode"] = names.get(m["inside"].lower())
            if m["inside_mode"] is None or m["inside_mode"] is m:
                m["inside_mode"] = None
                log("%s: inside %s: no other mode of ours has that name; it can never start" % (m["file"], m["inside"]))
            else:
                log("%s: runs inside %s (starts only while it runs, ends with it)" % (m["file"], m["inside_mode"]["name"]))
        if m["in_place_of"]:
            log("%s: in place of the game's %s" % (m["file"], " ".join(sorted(m["in_place_of"]))))
    for m in out:
        if m["needs"]:
            m["needs_mode"] = names.get(m["needs"].lower())
            if m["needs_mode"] is None or m["needs_mode"] is m:
                m["needs_mode"] = None
                log("%s: start_needs %s: no other mode of ours has that name; it can never start" % (m["file"], m["needs"]))
    log("%d custom mode(s) from %s" % (len(out), d))
    return out, title


def start_rules(game, fn, m, cfg):
    """PAD-1424: JJP's start rules (MODES.md "Start rules from the game's hook lists")."""
    m["combo"] = switches(game, fn, "start_combo", cfg.get("start_combo", ""))
    m["combo_seconds"] = max(0, to_int(cfg.get("combo_seconds"), 5))      # 0: no time limit (PAD-1508)
    m["start_score"] = to_int(cfg.get("start_score"), 0)
    m["start_on"] = set(w.lower() for w in cfg.get("start_on", "").replace(",", " ").split())
    m["start_after"] = set(w.lower() for w in cfg.get("start_after", "").replace(",", " ").split())
    m["once"] = cfg.get("start_once") or "no"
    m["reset_ball"] = (cfg.get("start_count_reset") or "game") == "ball"
    m.update(combo_at=0, combo_time=0.0, ran_ball=False, ran_game=False, score_fired=set())
    if m["combo"] or m["start_on"] or m["start_after"] or m["start_score"] > 0:
        log("mode %s start rules: on %s; after %s; score %d; combo %s within %d s; once %s; count reset %s" % (
            fn, " ".join(sorted(m["start_on"])) or "-", " ".join(sorted(m["start_after"])) or "-",
            m["start_score"], " ".join(m["combo"]) or "-", m["combo_seconds"], m["once"],
            "ball" if m["reset_ball"] else "game"))


def _lines(cfg, key):
    return [ln.strip() for ln in (cfg.get(key) or "").split("\n") if ln.strip()]


def spike2_rules(game, fn, m, cfg):
    """PAD-1508: Spike 2's rules, the JJP runtime's keys (tools/jjp_emu/MODES.md "Spike 2's rules")."""
    def pairs(key):
        out = []
        for ln in _lines(cfg, key):
            w = ln.split()
            if len(w) >= 2 and to_int(w[-1], -1) >= 0:
                out.append((switches(game, fn, key, " ".join(w[:-1])), to_int(w[-1])))
            else:
                log("%s: %s %s: wants <switches> <points>; skipped" % (fn, key, ln))
        return out
    m["shot_points"] = pairs("shot_points")
    m["penalty"] = pairs("penalty")
    m["ladder_rising"] = (cfg.get("points_ladder") or "fixed") == "rising"
    m["end_shots"] = switches(game, fn, "end_shots", cfg.get("end_shots", ""))
    m["start_max"] = max(0, to_int(cfg.get("start_max"), 0))
    m["cooldown"] = max(0, to_int(cfg.get("cooldown"), 0))
    also = []
    for ln in _lines(cfg, "start_also"):
        w = ln.split()
        count = 1
        if len(w) > 1 and to_int(w[-1], -1) > 0:
            count, w = min(99, to_int(w[-1])), w[:-1]
        also.append({"switches": switches(game, fn, "start_also", " ".join(w)), "count": count, "got": 0})
    if also and not m["start"]:
        log("%s: start_also adds to start, and there is no start line: ignored" % fn)
        also = []
    m["start_also"] = also
    w = (cfg.get("start_needs") or "").split()
    m["needs_ball"] = bool(w) and w[-1] == "ball"
    if w and w[-1] in ("ball", "game"):
        w = w[:-1]
    m["needs"], m["needs_mode"] = " ".join(w), None
    at = []
    for ln in _lines(cfg, "sound_at"):
        w = ln.split(None, 1)
        if len(w) == 2 and to_int(w[0], 0) > 0:
            at.append({"secs": to_int(w[0]), "sound": w[1].strip(), "done": False})
        else:
            log("%s: sound_at %s: wants <seconds left> <sound>; skipped" % (fn, ln))
    m["sound_at"] = at
    m["shot_every"] = max(0, to_int(cfg.get("sound_shot_every"), 0))
    m["lamp_pattern"] = (cfg.get("lamp_pattern") or "").lower()
    m.update(runs_game=0, ended_at=0.0)
    # PAD-1508 (run 2): a mode inside another of ours, and a mode in a game mode's place
    m["inside"], m["inside_mode"] = (cfg.get("inside") or "").strip(), None
    m["hold_cfg"] = dict((k, cfg.get(k)) for k in ("game_modes", "hold_multiballs", "allow_game_modes"))  # PAD-2487
    m["in_place_of"] = set(w.lower() for w in (cfg.get("in_place_of") or "").replace(",", " ").split())
    if any((m["shot_points"], m["penalty"], m["ladder_rising"], m["end_shots"], m["start_max"], m["cooldown"],
            m["start_also"], m["needs"], m["sound_at"], m["shot_every"], m["lamp_pattern"])):
        log("mode %s Spike 2 rules: %d shot_points, %d penalty, ladder %s, end shots %s, start_max %d, "
            "cooldown %d s, %d start_also, start_needs %s, %d sound_at, shot sound every %d, lamp pattern %s" % (
                fn, len(m["shot_points"]), len(m["penalty"]), "rising" if m["ladder_rising"] else "fixed",
                " ".join(m["end_shots"]) or "-", m["start_max"], m["cooldown"], len(m["start_also"]),
                (m["needs"] + (" (this ball)" if m["needs_ball"] else " (this game)")) if m["needs"] else "-",
                len(m["sound_at"]), m["shot_every"], m["lamp_pattern"] or "-"))


def wizard_rules(fn, m, cfg):
    """PAD-2367: a wizard mode (JJP's start_all and its progress board, MODES.md "Wizard modes")."""
    m["all"] = []
    for w in cfg.get("start_all", "").replace(",", " ").split():
        if w.lower() not in m["all"]:
            m["all"].append(w.lower())
    n = to_int(cfg.get("start_all_count"), 0)
    m["all_need"] = min(n, len(m["all"])) if n > 0 else len(m["all"])
    m["all_got"] = {}                            # whose (pad_side_key): the set of the modes they played
    m["progress"] = []
    for ln in _lines(cfg, "progress"):
        w = ln.split()
        at = None
        if len(w) >= 6 and all(x.isdigit() for x in w[-4:]):
            at, w = box(" ".join(w[-4:])), w[:-4]
        if len(w) not in (2, 3) or w[0].lower() not in m["all"]:
            log("%s: progress %s: not <a start_all mode> <picture> [<unlit picture>] [x y w h]; skipped" % (fn, ln))
            continue
        m["progress"].append((w[0].lower(), w[1], w[2] if len(w) > 2 else None, at))
    m["prog_pic"] = cfg.get("progress_picture", "")
    m["prog_at"] = box(cfg.get("progress_at"))
    m["prog_secs"] = max(1, to_int(cfg.get("progress_seconds"), 5))
    m.update(prog_until=0.0, prog_lit=None, prog_layers={})
    if m["all"]:
        log("mode %s start_all: %d of %s; progress board: %s" % (fn, m["all_need"], " ".join(m["all"]), (
            "%d picture(s), %d s" % (len(m["progress"]) + bool(m["prog_pic"]), m["prog_secs"]))
            if m["progress"] or m["prog_pic"] else "none"))


SELECT_SECONDS, SELECT_HELD, SELECT_MAX = 10, 9, 12      # Stern's (tools/spike2_emu/modes/sdk/mode_file.c)
SELECT_RGB = 0xffd24a


def ends_and_select(game, fn, m, cfg):
    """PAD-2493: what ends the mode, the list it is picked from, and its scoring shots' lamps. The last ones are lines
    PAD writes from light_shots and starts_on (tools/mode_ties/ties.py)."""
    w = (cfg.get("ends_on") or "drain").lower().split()
    m["ends_on"], m["end_event"] = w[0], (w[1] if w[0] == "event" and len(w) > 1 else None)
    m["select"] = (cfg.get("starts_on") or "shot").strip().lower() == "select"
    m["select_title"] = (cfg.get("select_title") or "").strip()[:32]
    btn = switches(game, fn, "select_buttons", cfg.get("select_buttons", ""))
    m["select_buttons"] = btn if len(btn) == 3 else []
    m["select_hold"] = switches(game, fn, "select_hold", cfg.get("select_hold", ""))
    m["shot_lamps"] = cfg.get("shot_lamps", "").replace(",", " ").split()
    m["shot_lamp_color"] = (cfg.get("shot_lamp_color") or "ffffff").lstrip("#")[:6].lower()
    m["shot_lamp_pattern"] = (cfg.get("shot_lamp_pattern") or "blink").strip().lower()
    m["carried"] = False
    if m["select"] and not m["select_buttons"]:
        log("mode %s: starts_on = select: no buttons for the list, so its start shot starts it" % fn)


def lamps_coils_balls(game, fn, m, cfg):
    """PAD-1424: lamps on the game's LED controller, its coils, its balls (MODES.md "Balls and coils")."""
    ends_and_select(game, fn, m, cfg)
    m["lamps"] = [w for w in cfg.get("lamps", "").replace(",", " ").split()]
    m["lamp_color"] = (cfg.get("lamp_color") or "ffffff").lstrip("#")[:6].lower()
    m["lamp_blink"] = max(0, min(10, to_int(cfg.get("lamp_blink"), 4)))
    mb = cfg.get("multiball", "").split()
    m["mb_balls"] = max(0, min(6, to_int(mb[0], 0))) if mb else 0
    m["mb_save"] = max(0, min(120, to_int(mb[1], 10))) if len(mb) > 1 else 10
    m["mb_on"] = switches(game, fn, "multiball_on", cfg.get("multiball_on", ""))
    m["mb_last"] = (cfg.get("multiball_until") or "one_ball").strip().lower() == "last_ball"       # PAD-2367
    m["start_at"] = switches(game, fn, "start_at", cfg.get("start_at", ""))
    MX.parse(m, cfg)                                                                               # PAD-2367
    m.update(pending=None, pending_side=None, mb_told=False)
    ab = cfg.get("add_ball", "").replace(",", " ").split()
    times = 1
    if ab and ab[-1].isdigit() and len(ab) > 1:
        times = max(1, min(6, int(ab[-1])))
        ab = ab[:-1]
    m["add_ball"] = switches(game, fn, "add_ball", " ".join(ab))
    m["add_times"] = times
    m["ball_save"] = max(0, min(120, to_int(cfg.get("ball_save"), 0)))
    for k in ("coil_start", "coil_shot", "coil_complete"):
        w = cfg.get(k, "").split()
        m[k] = (w[0], to_int(w[1], 0) if len(w) > 1 else 0) if w else None
    w = cfg.get("coil_hold", "").split()
    m["coil_hold"] = (w[0], max(100, min(5000, to_int(w[1], 1000))) if len(w) > 1 else 1000,
                      max(1, min(16, to_int(w[2], 8))) if len(w) > 2 else 8) if w else None
    on = (cfg.get("coil_hold_on") or "shots").strip()
    m["hold_on"] = on if on in ("shots", "start") else switches(game, fn, "coil_hold_on", on)
    m["holds_ok"] = (cfg.get("coil_holds") or "off") == "on"
    m.update(mb_served=False, mb_at=0.0, one_since=0.0, added=0, lamps_on=[], held=None)
    # PAD-1424: a mode's own files (in pad/modes beside the .mode)
    m["sound_channel"] = (cfg.get("sound_channel") or "fanfare").lower()
    m["music"] = cfg.get("music", "")
    m["picture"] = cfg.get("picture", "")
    m["video"] = cfg.get("video", "")
    m["picture_at"] = box(cfg.get("picture_at"))
    m["video_at"] = box(cfg.get("video_at"))
    m["video_loop"] = (cfg.get("video_loop") or "yes") != "no"
    m["video_end"] = cfg.get("video_end", "")               # PAD-2492: the clip after the mode has ended
    m["video_end_at"] = box(cfg.get("video_end_at") or cfg.get("video_at"))
    m["by_mode"] = by_mode(fn, cfg)
    m.update(media_layers=None, music_on=False)


BY_MODE_KEYS = ("sound_start", "sound_shot", "sound_complete", "sound_end", "music")
END_CLIP_MAX = 30.0         # PAD-2492: the longest a clip after a mode stays up


def by_mode(fn, cfg):
    """PAD-2492: sound_by_mode, {music mode: {which sound: its file or game sound}}."""
    out = {}
    for ln in _lines(cfg, "sound_by_mode"):
        w = ln.split(None, 2)
        n = to_int(w[0], 0) if w else 0
        if len(w) < 3 or not 2 <= n <= SND_MAX or w[1] not in BY_MODE_KEYS:
            log("%s: sound_by_mode %s: not a music mode (2 to %d), a sound and its file; skipped" % (fn, ln, SND_MAX))
            continue
        out.setdefault(n, {})[w[1]] = w[2].strip()
    return out


SOUND_EXTS = ("ogg", "wav", "mp3")


def is_file(v):
    return "." in (v or "") and v.rsplit(".", 1)[1].lower() in SOUND_EXTS + ("png", "jpg", "jpeg", "mp4")


def box(v):
    """x y w h in percent of the screen (picture_at / video_at), 0 0 100 100 when absent or bad."""
    w = [to_int(x, -1) for x in (v or "").split()]
    if len(w) != 4 or min(w) < 0 or w[2] <= 0 or w[3] <= 0:
        return (0, 0, 100, 100)
    return tuple(w)


def _who(side):
    """PAD-2367: a log line's name for pad_side_key()'s value."""
    return "side %d" % side[1] if isinstance(side, tuple) else "player %d" % (side + 1)


def place(cfg, key):
    """PAD-2367: a box key's x y w h in percent, or None when the mode does not place it."""
    return box(cfg.get(key)) if (cfg.get(key) or "").strip() else None


def _norm(name):
    return "_".join((name or "").split()).lower()


def _item(collection, name):
    """A lamp, LED or coil of the game's by its name as a mode file writes it (spaces as _)."""
    if collection is None:
        return None
    try:
        it = getattr(collection, name, None)
        if it is not None and hasattr(it, "name"):
            return it
    except Exception:
        pass
    want = _norm(name)
    try:
        for it in collection:
            if _norm(getattr(it, "name", "")) == want:
                return it
    except Exception:
        pass
    return None


#: switches that are not the playfield (valid_playfield is the ball's first playfield switch)
NOT_PLAYFIELD = ("trough", "shooter", "plunge", "launch", "flipper", "eos", "start", "coin", "door", "tilt",
                 "slam", "outhole", "drain", "button", "service", "volume", "menu", "eject", "enter",
                 "exit", "up", "down")


def is_playfield(name):
    """By the switch's name: the trough, the shooter lane, the buttons and the coin door are not."""
    import re
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", name or "")   # leftInlane, slingRight, sw_1
    for w in words:
        w = w.lower()
        if any(w == x or (len(x) > 3 and w.startswith(x)) for x in NOT_PLAYFIELD):
            return False
    return bool(words)


def switches(game, fn, key, v):
    names = _switch_names(game)
    out = []
    for w in v.replace(",", " ").split():
        n = w if w in names else names.get(w.lower()) if not w.isdigit() else _by_number(game, w)
        if not n:
            log("%s: %s %s is not one of this game's switches (ignored)" % (fn, key, w))
        elif n not in out:
            out.append(n)
    return out


def _switch_names(game):
    d = {}
    for sw in _items(game.switches):
        d[sw.name] = sw.name
        d.setdefault(sw.name.lower(), sw.name)
    return d


def _by_number(game, w):
    for sw in _items(game.switches):
        if str(getattr(sw, "number", "")) == w:
            return sw.name
    return None


def _items(group):
    """The items of one of the game's collections (procgame's AttrCollection iterates them)."""
    try:
        return list(group or ())
    except TypeError:
        return []


# ============================================================================ the runtime mode
def make_runtime(game, modes, title, port=""):
    from procgame.game.advancedmode import AdvancedMode
    return AV.mode_class(game, _runtime_class(AdvancedMode), "runtime")(game, modes, title, port)


def _runtime_class(base):
    class PadRuntime(base):
        """Every custom mode of the folder, inside one mode of the game's."""

        def __init__(self, game, modes, title, port=""):
            self.pad_modes = modes
            self.pad_title = title
            self.port_path = port
            self.ball_live = self.pad_game_on = False
            self.shown = None
            self.measured = False
            self.voices = []            # [[key, sounds, asked at]] voices of ours not yet heard
            self.last_tick = None
            self.panel_key = None
            self.unity_sent = self.unity_again = 0.0
            super(PadRuntime, self).__init__(game=game, priority=PRIORITY, mode_type=base.Game)
            self.valid_seen = False
            self.save_done, self.valid_at = False, 0.0                 # PAD-2496
            self.mb_since, self.mb_was = 0.0, False
            self.last_running = None
            self.all_running = None                                    # PAD-2367
            self.extra_seen = -1
            self.rules_at = 0.0
            self.mix = MX.Mix(self, log, lambda: time.time(), PV.Gate)      # PAD-2367
            if AV.on(self.game):                                       # PAD-2375: game_sounds
                AV.on(self.game).sound.refuse = self.mix.refused
            self.co_cur, self.co_banner_until, self.co_sc, self.co_n = None, 0.0, [0, 0, 0, 0], 0   # PAD-2137
            seen = self.pad_seen = []
            self.blocks = PBK.Player(PBK.Host(self, {"log": log, "award": pad_award, "balls": _balls_in_play,
                                                     "player": _player_index, "item": _item, "priority": PRIORITY,
                                                     "save_left": own_save_left, "save_set": own_save_set,
                                                     "running": _running_modes,
                                                     "side": lambda g: self.pad_side_key(),
                                                     "setting": setting_value,          # PAD-2367
                                                     "all_played": self.pad_all_got,
                                                     "online": self.pad_online_add,     # PAD-2369
                                                     "text_only": lambda: unity_client(self.game) is not None}), modes)
            # PAD-2369: a blocks mode's gauge, menu and clip over whatever is drawn, and who has the flippers off
            self.over_layer = self.over_base = self.over_key = None
            for m in self.blocks.coded:                                # PAD-2495
                CODE.attach(self.blocks, m)
            self.block_clip = None          # (mode, its layer, when it goes or 0)
            self.flips_off, self.flips_video, self.flips_at = False, False, 0.0
            self.menu_mix = False           # an open menu holds the ball's ejects
            self.blocks.store = SAVED["store"]                         # PAD-2133: None when the row is off
            if self.blocks.clock is not None:                          # PAD-2392: Try it watches: one clock for all
                globals()["time"] = self.blocks.clock
            want_all = any("valid_playfield" in m.get("start_on", ()) for m in modes) or any(
                m["blocks"].any_switch() for m in self.blocks.modes) or IDLE["on"] or self.blocks.coded      # PAD-2164: every switch
            names = list(_switch_names(game).values()) if want_all else []
            if title.get("practice_game") and not want_all:      # PAD-2747: a practice game sees the ball reach the playfield
                names = [n for n in _switch_names(game).values() if is_playfield(n)]
                for n in names:
                    if n not in seen:
                        seen.append(n)
                        self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.pad_switch)
                names = []
            for m in modes:
                for n in (m["start"] + m["shots"] + m.get("combo", []) + m.get("mb_on", []) + m.get("add_ball", []) + m.get("start_at", [])
                          + (m["hold_on"] if isinstance(m.get("hold_on"), list) else []) + names
                          + (m["blocks"].switch_names() if m.get("blocks") is not None else [])):
                    if n not in seen:
                        seen.append(n)
                        self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.pad_switch)
            self.layer = None
            self.feed = [0, 0.0]            # PAD-2375: balls still to serve for the plunger, since
            self.pad_video = None           # PAD-1675: the video mode playing, if one is
            self.pad_chat = None            # PAD-2580: join_chat
            self.end_clip = None            # PAD-2492: the clip after a mode, (mode, its layer, when it goes)
            # PAD-1675: while a video mode plays, its three buttons are its own: the game never sees them (Start
            # would add a player, a flipper button changes the game's lanes)
            vb = []
            for m in modes:
                for n in ((m.get("vmode") or {}).get("buttons") or ()):
                    if n and n not in vb:
                        vb.append(n)
            # PAD-2369: its own mode, above the game's switch monitor (Houdini's, at 32767, adds a player on Start
            # and stops the press there: ours never heard it)
            self.sel_want = []              # PAD-2493: the modes whose start was just earned and that are picked from a list
            mb = self.blocks.menu_buttons()
            for m in modes:
                mb += [n for n in (m.get("select_buttons") or ()) if m.get("select") and n not in mb]
            if CARDS["chars"]:                                             # PAD-2496
                CARDS["buttons"] = switches(self.game, "title.cfg", "character_buttons", title.get("character_buttons", ""))
                if len(CARDS["buttons"]) != 3:
                    log("characters: no buttons to pick one with, so there are none")
                mb += [n for n in CARDS["buttons"] if n not in mb]
            self.pad_keys = _keys_class(base)(self.game, self, vb, mb)
            log("switch handlers on %s" % (" ".join(seen) or "-"))
            self.holds = HO.Holds(self, title, _running_modes, log)      # PAD-2487
            self.holds.install()
            if any(m.get("in_place_of") for m in modes) or self.blocks.claims() or self.holds.on:
                self.pad_hook_queue()

        def pad_live_switches(self, m, b):
            """PAD-2746: what a mode changed while the game runs hears and takes the place of -> "", or why that needs
            the game to start again."""
            menu = [b.name_of("bsw", i) for i in b.buttons] if b.menus else []
            if [n for n in menu if n and n not in self.pad_keys.names]:
                return "it has a menu now"
            names = b.switch_names() + (list(_switch_names(self.game).values()) if b.any_switch() else [])
            for n in names:
                if n not in self.pad_seen:
                    self.pad_seen.append(n)
                    self.add_switch_handler(name=n, event_type="active", delay=None, handler=self.pad_switch)
            if any(h[0] == "place" for h, _b in b.scripts) and not getattr(
                    getattr(getattr(self.game, "modes", None), "add", None), "pad_hooked", False):
                self.pad_hook_queue()
            return ""

        def pad_hook_queue(self):
            """in_place_of (PAD-1508): every mode the game starts goes through game.modes.add
            (SkeletonGame's mode queue); ours looks at it first."""
            q = getattr(self.game, "modes", None)
            orig = getattr(q, "add", None)
            if orig is None or getattr(orig, "pad_hooked", False):
                log("in_place_of cannot work: the game's mode queue has no add()")
                return
            rt = self

            def add(mode, *a, **k):
                try:
                    if mode is not rt and rt.pad_in_place(mode):
                        return None
                    if mode is not rt and rt.blocks.place(mode, orig):     # PAD-2042: a Blocks mode's place
                        return None
                except Exception:
                    log("in_place_of failed: %s" % traceback.format_exc())
                try:
                    if mode is not rt and rt.holds.refuse_add(mode):        # PAD-2487: held off
                        return None
                except Exception:
                    log("hold: the mode queue: %s" % traceback.format_exc())
                return orig(mode, *a, **k)
            add.pad_hooked = True
            try:
                q.add = add
                log("in_place_of: the game's mode queue is ours to look at first")
            except Exception:
                log("in_place_of cannot work: the game's mode queue cannot be wrapped")

        # ------------------------------------------------------------ the game's events
        def mode_started(self):
            log("PadRuntime started with the game (mode queue)")
            self.pad_keys_join()

        def pad_keys_join(self):
            if self.pad_keys.names and self.pad_keys not in _items(self.game.modes):
                self.game.modes.add(self.pad_keys)

        def mode_stopped(self):
            if self.pad_keys.names:
                self.game.modes.remove(self.pad_keys)
            self.pad_stop_all("the game ended")
            if self.blocks is not None:
                self.blocks.bot_game_over()                            # PAD-2579
            self.pad_vote("game_end")                                  # PAD-2580: a game that ended with no word of it
            self.layer = None                       # PAD-2375: apiav keeps showing what no one takes away

        def evt_game_starting(self):
            self.ball_live = False
            self.pad_game_on = True                                    # PAD-2579
            self.pad_ball_over = True
            self.pr_game_start()                                       # PAD-2132
            COMP["game"] = COMP["row"] if COMP["on"] else 0            # PAD-2131: latched for the game
            if COMP["on"]:
                log("competition: game start - %s" % ("On: no handicap, no co-op, the draws seeded at each ball"
                                                      if COMP["game"] else "Off: a standard game"))
            COOP["game"] = COOP["style"] if COOP["on"] and not COMP["game"] else 0   # PAD-2137: latched for the game
            self.co_cur, self.co_banner_until, self.co_sc, self.co_n = None, 0.0, [0, 0, 0, 0], 0
            cards_new()                                                # PAD-2496
            if COOP["on"]:
                log("co-op: game start - %s" % ("Co-op: the players are one team" if COOP["game"] == 1 else
                                                 "Teams: players 1 and 3 against 2 and 4" if COOP["game"] == 2 else
                                                 "Off: each player for themselves"))
            self.pad_feed("game_start")
            tr = _state["trace"]
            if tr is not None:
                try:
                    tr.game_start(_closed_now(self.game, tr))
                except Exception:
                    log("input trace: the game's start: %s" % traceback.format_exc())
            for m in self.pad_modes:
                self.pad_stop(m, "")
                m["hits"] = 0
                m.update(combo_at=0, ran_game=False, score_fired=set(), runs_game=0, ended_at=0.0, side_st={})
                m["pending"] = None                                    # PAD-2367: an earned start is this game's
                m.update(all_got={}, prog_until=0.0, prog_lit=None)
                for a in m.get("start_also", ()):
                    a["got"] = 0
            saved_check("a game start")                                # PAD-2133: before the saved values are read
            self.blocks.game_start()
            log("game starting: start counts reset")

        def evt_ball_starting(self):
            self.ball_live = True
            self.pad_ball_over = False
            g = self.game
            self.save_done, self.save_ours, self.valid_at = False, False, 0.0       # PAD-2496: this ball's own ball save
            self.ball_at = (_player_index(g), time.time())
            self.pr_last_ball()                                        # PAD-2132: a practice ball is the last
            IDLE["last"] = time.time()                                 # PAD-2164: a ball's clock starts at its start
            ball, of = to_int(str(getattr(g, "ball", 0)), 0), to_int(str(getattr(g, "balls_per_game", 0)), 0)
            log("ball starting (ball %s of %s, player %d)" % (ball, of, _player_index(g) + 1))
            self.pad_feed("ball_start", _player_index(g) + 1, ball)
            seed = comp_reseed(ball)                # PAD-2131: every player's ball n draws alike
            if seed is not None:
                log("competition: ball %d - the game's random draws reseeded (seed %d)" % (ball, seed))
            self.valid_seen = False
            self.mb_since, self.mb_was = 0.0, False
            self.last_running = None
            self.all_running = set()                # PAD-2367: a mode the game starts with the ball counts too
            self.extra_seen = -1
            self.pad_side_turn()                    # PAD-2137: the side up's progress
            self.blocks.ball_start()
            self.pad_carry_on()
            for m in self.pad_modes:
                m["ran_ball"], m["combo_at"] = False, 0
                if m.get("reset_ball"):
                    m["hits"] = 0
                    for a in m.get("start_also", ()):
                        a["got"] = 0
            self.pad_event("ball_start")
            if ball == 1:
                self.pad_event("first_ball")
            if ball > 0 and of > 0 and ball >= of and _extra_balls(g) <= 0:
                self.pad_event("last_ball")
            if self.port_path and not self.measured:
                self.measured = True
                self.pad_measure()
            self.pad_coop_scores()
            if COOP["game"] and self.co_n >= 2:     # PAD-2137: the sides' scores for 4 s
                self.co_banner_until = time.time() + CO_BANNER
                t, v = coop_banner(COOP["game"], self.co_sc[:self.co_n])
                log("co-op: ball start, player %d (side %d) - %s %s" % (
                    _player_index(g) + 1, self.pad_side(), t, v))
                self.panel_key = None
                self.pad_draw()
            self.pad_all_ball()                     # PAD-2367: the wizard modes' boards
            self.pr_ball_start()                    # PAD-2132: the pick starts

        def pad_measure(self, tries=8):
            """What game.score(1000) scores.  Legends of Valhalla scores nothing until its score display has seen the
            ball start too, so a 0 is asked again each second (PAD-2375)."""
            before = pad_score(self.game)
            got = pad_award(self.game, 1000)        # the score's change: a title's score() may return None
            log("points scale: game.score(1000) scored %r (score %r -> %r, multiplier %r)" % (
                got, before, pad_score(self.game), getattr(self.game, "multiplier", 1)))
            if not got and tries > 1 and hasattr(self, "delay"):
                self.delay(name="pad_measure", event_type=None, delay=1.0, handler=self.pad_measure, param=tries - 1)
                return
            self.write_port(got)

        # ------------------------------------------------------------ practice games (PAD-2132)
        def pr_game_start(self):
            P = PRACTICE
            kind, m = P["menu"].chosen() if P["open"] else P["armed"] or ("", None)
            P.update(armed=None, again_at=0.0, game=None, flip_off=False, started=False, ball_at=0.0, end_at=0.0, own_at=0.0)
            pg = _state.get("page")
            if pg is not None:
                pg.st_game_start()                  # PAD-2367
            TYPES.update(game=None, over=False, had=set(), best={})
            if kind in ("mode", "game"):
                P["game"] = m
                if kind == "game":
                    m["running"] = False
            elif kind == "type":
                TYPES["game"], TYPES["over"] = m, (m["cfg"].get("game_over") or "no").strip().lower() == "yes"
                log('game type: "%s" picked%s' % (m["cfg"]["game_type"].strip(), " - each player has one ball at it" if TYPES["over"] else ""))
            if P["open"] and pg is not None:
                pg.pr_close("a practice game" if kind in ("mode", "game") else "a game type" if kind else "a normal game")
            if P["game"] is not None:
                log('practice: "%s" picked - a practice game (ball save %d s, auto quit %d s)' % (
                    pr_label(P["game"]), P["save"], P["quit"]))

        def pr_last_ball(self):
            P = PRACTICE
            if pr_plays() is None:
                return
            g = self.game
            ball = to_int(str(getattr(g, "ball", 0)), 0)
            if P["old_balls"] is None:
                P["old_balls"] = getattr(g, "balls_per_game", None)
            if ball > 0:
                g.balls_per_game = ball
                log("practice: the player's last ball (ball %d, the game had %s)" % (ball, P["old_balls"]))

        def pr_ball_start(self):
            P, T = PRACTICE, TYPES
            if T["game"] is not None and not T["over"]:     # PAD-2367: a game type's mode, on each player's first ball
                p = _player_index(self.game)
                if to_int(str(getattr(self.game, "ball", 0)), 0) == 1 and p not in T["had"] and not T["game"]["running"]:
                    T["had"].add(p)
                    self.pad_start(T["game"])
                return
            m = pr_plays()
            if m is None:
                return
            now = time.time()
            P.update(ball_at=now, flip_at=now, end_at=0.0, started=False)
            if m.get("own"):
                P["own_at"], m["running"] = 0.0, False
                if m["at_ball"]:
                    self.pr_own_start(m, "with the ball")
                elif P["save"] > 0:
                    self.pad_ball_save(m, P["save"])
                return
            if not m["running"]:
                self.pad_start(m)
                P["started"] = bool(m["running"])
            if P["save"] > 0 and not T["over"]:
                self.pad_ball_save(m, P["save"])

        def pr_own_start(self, m, why):
            """PAD-2747: a mode of the game's own, the way the game starts it. Failing, the ball plays on."""
            P = PRACTICE
            P["own_at"] = P["flip_at"] = time.time()
            self.pr_watch_flippers()
            log("practice: %s of the game's own is started (%s)" % (m["name"], why))
            try:
                m["go"](self.game)
            except Exception:
                log("practice: %s would not start: %s" % (m["name"], traceback.format_exc()))
            if m["at_ball"] and P["save"] > 0:
                self.pad_ball_save(m, P["save"])

        def pr_watch_flippers(self):
            """Notes in PRACTICE["held_off"] when the game itself turns the flippers off, as in a mode's intro."""
            g = self.game
            PRACTICE["held_off"] = False
            if getattr(g, "pad_flippers", None) is not None:
                return
            g.pad_flippers = orig = g.enable_flippers

            def enable_flippers(*a, **k):
                PRACTICE["held_off"] = not (a[0] if a else k.get("enable", True))
                return orig(*a, **k)
            g.enable_flippers = enable_flippers

        def pr_own_tick(self, m, now):
            """Whether the game's own mode has had its start; keeps its "running" as the game has it."""
            P = PRACTICE
            if not P["own_at"]:
                if not self.valid_seen and now - P["ball_at"] < PR_OWN_LANE:
                    P["flip_at"] = now              # the ball waits in the lane: the auto quit has not begun
                    return False
                self.pr_own_start(m, "the ball is on the playfield" if self.valid_seen else "%d s in the lane" % PR_OWN_LANE)
            try:
                on = bool(m["on"](self.game))
            except Exception:
                on = False
                if not m.get("said"):
                    m["said"] = True
                    log("practice: %s: cannot see whether it runs: %s" % (m["name"], traceback.format_exc()))
            if on != m["running"]:
                m["running"] = on
                log("practice: %s of the game's own %s" % (m["name"], "RUNS" if on else "ENDED"))
            if (not on and not P["started"]) or (P.get("held_off") and now - P["own_at"] < PR_OWN_INTRO):
                P["flip_at"] = now                  # its intro plays: the auto quit has not begun
            return True

        def pr_drain(self):
            """The mode of a game type whose ball is over, or None: a ball in the shooter lane is sent out to drain."""
            return TYPES["game"] if TYPES["over"] and PRACTICE["flip_off"] else None

        def pr_tick(self, now):
            P = PRACTICE
            m = pr_plays()
            if m is None or P["ball_at"] <= 0 or not self.ball_live:
                return
            if P["flip_off"]:
                # PAD-2357: a mode of the game's own can turn them on again (Dutch Pinball's special flippers)
                if getattr(self.game, "flippers_enabled", None) is True and now - P.get("off_at", 0.0) >= 0.25:
                    P["off_at"] = now
                    self.game.enable_flippers(False)
                if m.get("own") and now - P.get("save_at", 0.0) >= 0.5:
                    P["save_at"] = now
                    self.pr_save_off()              # PAD-2747: the game's own mode can start a ball save of its own
                return
            if m.get("own") and not self.pr_own_tick(m, now):
                return
            if m["running"]:
                P["started"] = True
            late = now - P["own_at"] >= OWN.PRACTICE_WAIT if m.get("own") else now - P["ball_at"] >= PR_START_WAIT
            if P["end_at"] and m["running"] and m.get("own"):
                P["end_at"] = 0.0                   # a mode of the game's in two parts: the next one began
            if not P["end_at"] and ((P["started"] and not m["running"]) or (not P["started"] and late)):
                P["end_at"] = now
                log("practice: %s %s - the flippers go off in %g s" % (
                    pr_label(m), "is over" if P["started"] else "did not start", PR_END_QUIET))
            why = None
            if P["end_at"] and now - P["end_at"] >= PR_END_QUIET:
                why = "the mode is over"
            elif not TYPES["over"] and P["quit"] > 0 and now - P["flip_at"] >= P["quit"]:
                why = "no flipper for %d s" % P["quit"]
            if why is None:
                return
            P["flip_off"] = True
            try:
                self.game.enable_flippers(False)
            except Exception:
                log("practice: the flippers would not go off: %s" % traceback.format_exc())
            if TYPES["over"] or m.get("own"):       # PAD-2367: nothing brings the ball back
                P["save_at"] = now
                self.pr_save_off()
            if m.get("stop") and m["running"]:
                try:
                    m["stop"](self.game)
                except Exception:
                    log("practice: %s would not stop: %s" % (m["name"], traceback.format_exc()))
            log("practice: %s - the flippers are off, the ball drains" % why)

        def pr_save_off(self):
            try:
                t = getattr(self.game, "trough", None)
                if _timed_trough(t) and t.is_ball_save_active():       # it also saves a ball that hit too few switches
                    t.playfield_validated = True
                    t.enable_ball_save(time=0)
                bs = getattr(self.game, "ball_save", None)
                if bs is not None and bs.is_active():
                    bs.disable()
            except Exception:
                log("practice: the ball save would not end: %s" % traceback.format_exc())

        def pr_ball_end(self):
            P = PRACTICE
            P["ball_at"] = 0.0
            if pr_plays() is not None:          # PAD-2357: an extra ball won in it would play the last ball again
                try:
                    p = self.game.current_player()
                    if p is not None and int(getattr(p, "extra_balls", 0) or 0) > 0:
                        log("practice: %d extra ball(s) not played, the practice game ends" % p.extra_balls)
                        p.extra_balls = 0
                except Exception:
                    log("practice: the extra balls: %s" % traceback.format_exc())
            if not P["flip_off"]:
                return
            P["flip_off"] = False
            self.pr_flippers_on()

        def pr_flippers_on(self):
            try:
                self.game.enable_flippers(True)
            except Exception:
                pass

        def pr_game_end(self):
            P = PRACTICE
            if pr_plays() is None:
                TYPES["game"] = None                # PAD-2367
                return
            self.pr_ball_end()
            self.pr_flippers_on()
            if P["old_balls"] is not None:
                try:
                    self.game.balls_per_game = P["old_balls"]
                except Exception:
                    pass
                P["old_balls"] = None
            if TYPES["over"]:                       # PAD-2367
                log('game type: "%s" is over' % TYPES["game"]["name"])
                TYPES.update(game=None, over=False)
                return
            log("practice: the practice game is over (not posted)")
            P["again"], P["again_at"] = P["game"], time.time() + PR_AGAIN

        def st_game_end(self):
            """PAD-2367: the places the players' best totals make, each player asked for the initials once in attract."""
            TYPES["new"] = st_places(TYPES["best"])
            took = dict(((t["m"]["file"], x["p"]), i) for x in TYPES["new"] for t, _n, i in x["at"])
            for t in TYPES["tables"]:
                for k in sorted(k for k in TYPES["best"] if k[0] == t["m"]["file"]):
                    log("score table: player %d's %d %s" % (k[1] + 1, TYPES["best"][k], 'makes place %d of "%s"' % (
                        took[k] + 1, t["m"]["name"]) if k in took else 'makes no place of "%s"' % t["m"]["name"]))
            TYPES["best"] = {}
            pg = _state.get("page")
            if TYPES["new"] and pg is not None:
                pg.st_begin()

        # ------------------------------------------------------------ co-op and teams (PAD-2137)
        def pad_side(self):
            """The side of the player up: 1 in co-op, 1 or 2 in teams, else the player (1-4)."""
            return coop_team(COOP["game"], _player_index(self.game) + 1)

        def pad_side_key(self):
            """What per-player progress is kept under: the player index (0-3) with co-op off, else the side."""
            return ("side", self.pad_side()) if COOP["game"] else _player_index(self.game)

        def pad_coop_scores(self):
            """The players' scores (the highest seen: a game empties its players as it ends) and their count."""
            sc = _all_scores(self.game)
            self.co_n = max(self.co_n, min(4, len(sc)))
            for i, v in enumerate(sc[:4]):
                if v > self.co_sc[i]:
                    self.co_sc[i] = v
            return self.co_sc

        def pad_side_score(self):
            """start_score's score: the player's, or in co-op and teams the side's added up."""
            if not COOP["game"]:
                return pad_score(self.game)
            sc = list(self.pad_coop_scores())
            p = _player_index(self.game)
            if 0 <= p < 4:
                sc[p] = max(sc[p], to_int(str(pad_score(self.game)), 0))
            return side_scores(COOP["game"], sc[:max(self.co_n, p + 1)]).get(self.pad_side(), 0)

        SIDE_KEYS = ("hits", "combo_at", "combo_time", "ran_game", "runs_game", "ended_at")

        def pad_side_turn(self):
            """Teams: a ball of the other side's puts its progress up (each mode's start count, start_also hits,
            combo, start_once / start_max marks, cooldown).  Co-op shares one side, as the game's players do."""
            if COOP["game"] != 2:
                self.co_cur = None
                return
            side = self.pad_side()
            if side == self.co_cur:
                return
            for m in self.pad_modes:
                st = m.setdefault("side_st", {})
                if self.co_cur is not None:
                    st[self.co_cur] = (dict((k, m.get(k)) for k in self.SIDE_KEYS),
                                       [a["got"] for a in m.get("start_also", ())])
                kept, got = st.get(side, ({"hits": 0, "combo_at": 0, "combo_time": 0, "ran_game": False,
                                           "runs_game": 0, "ended_at": 0.0}, None))
                m.update(kept)
                for i, a in enumerate(m.get("start_also", ())):
                    a["got"] = got[i] if got and i < len(got) else 0
            if self.co_cur is not None:
                log("teams: side %d up - its modes' progress (was side %d's)" % (side, self.co_cur))
            self.co_cur = side

        def pad_online(self, m, when, sw=None):
            """A mode's online lines for *when* (start, shot, won, end): add to the score feed's counts."""
            fd = _state.get("feed")
            for w, count, n, only in m.get("online") or ():
                if w != when or (when == "shot" and only and only != sw):
                    continue
                if fd is not None and fd.online_add(count, n):
                    log('"%s": online %s: %s %+d (now %d)' % (m["name"], when, count, n, fd.counts.get(count, 0)))

        def pad_online_add(self, m, count, n):
            """PAD-2369: a blocks mode's online_add: *n* more on the score feed's *count*, while the feed is on."""
            fd = _state.get("feed")
            if fd is not None and fd.online_add(count, n):
                log("online co-op: %s adds %d to %s (%d this game)" % (m["name"], n, count, fd.counts.get(count, 0)))

        def evt_ball_saved(self):
            self.pad_event("ball_saved")
            self.blocks.ball_saved()              # PAD-2743

        def pad_ball_over_cards(self):
            """PAD-2496: the ball's length for the longest ball, and no character list left up."""
            at, self.ball_at = self.__dict__.get("ball_at"), None
            if at is not None:
                cards_count("longest_ball", at[0], time.time() - at[1])

        def pad_character(self, now):
            """PAD-2496: a player of a co-op or teams game picks a character at their first ball, while it waits to be
            launched. Launching it takes the one shown."""
            p = _player_index(self.game)
            mn = self.blocks.menu
            if mn is not None and mn.get("chars"):
                if self.valid_seen:
                    log("characters: the ball is in play")
                    self.blocks.menu_pick()
                return
            if (not CARDS["chars"] or not COOP["game"] or not 0 <= p < 4 or CARDS["pick"][p] >= 0 or mn is not None
                    or self.valid_seen or len(CARDS["buttons"]) != 3 or not self.pad_playing() or self.pad_video is not None
                    or any(m["running"] and not m["carried"] for m in self.pad_modes)):
                return
            if len(_all_scores(self.game)) < 2:             # a one-player game has none; the second player may still come
                return
            rows = character_choices()

            def done(at):
                CARDS["pick"][p] = rows[at]
                name, ability, _line = CARDS["chars"][rows[at]]
                log("characters: player %d is %s (%s)" % (p + 1, name, ability))

            log("characters: player %d picks from %s" % (p + 1, ", ".join(CARDS["chars"][i][0] for i in rows)))
            self.blocks.list_open(None, "", [CARDS["chars"][i][0] for i in rows], SELECT_RGB, CARDS["buttons"], CH_SECONDS,
                                  False, done)
            self.blocks.menu["chars"] = ["PLAYER %d: %s" % (p + 1, (CARDS["chars"][i][2] or "choose").upper()) for i in rows]
            self.pad_draw()

        def pad_own_save(self, now):
            """PAD-2496: the game's own ball save longer or shorter by the player's level and character, once a ball:
            when it runs; or, where the game gives none, started 2 s into the ball."""
            if self.save_done or not self.pad_playing():
                return
            if Names.on is not None and Names.on.waiting(time.time()):
                return                                      # PAD-2690: a player's name may bring their level
            add = own_save_change(_player_index(self.game))
            if not add or any(m["running"] and m.get("ball_save") for m in self.pad_modes):
                self.save_done = not add and self.valid_seen
                return
            left = own_save_left(self.game)
            if self.valid_seen and not self.valid_at:
                self.valid_at = now
            if left <= 0 and (add < 0 or not self.valid_at or now - self.valid_at < 2):
                return
            if self.blocks.menu is not None or not (self.valid_seen or left > 0):
                return
            if CARDS["chars"] and COOP["game"] and not self.valid_seen:
                return                                      # a character still to be picked may change it
            self.save_done = True
            try:
                own_save_set(self.game, max(0, left + add))
                log("ball save: player %d's is %d s, the game's own %d s and %+d" % (
                    _player_index(self.game) + 1, max(0, left + add), left, add))
            except Exception:
                log("ball save: %s" % traceback.format_exc())

        def evt_ball_ending(self, args=None):
            self.pad_ball_over_cards()                  # PAD-2496
            self.pad_feed("ball_end")
            self.pad_trace_ball()
            self.blocks.ball_end()
            self.pad_stop_all("the ball ended", ball=True)
            self.pr_ball_end()                          # PAD-2132
            self.ip_resume("the ball ended")            # PAD-2164

        def evt_tilt_ball_ending(self):
            self.pad_ball_over_cards()                  # PAD-2496
            self.pad_feed("ball_end")
            self.pad_trace_ball()
            self.blocks.ball_end()
            self.pad_stop_all("the ball ended (tilt)", ball=True)
            self.pr_ball_end()                          # PAD-2132
            self.ip_resume("the ball ended")            # PAD-2164

        def pad_names(self, now):
            """PAD-2467: the name of the player whose turn it is: on the screen for 3.5 s, and spoken once."""
            nm = _state["feed"].names
            if nm is None:
                return
            try:
                if nm.tick(now) or (nm.banner and unity_client(self.game) is not None):
                    self.pad_draw()
            except Exception:
                nm.banner = None
                log("names: %s" % traceback.format_exc())

        def pad_vote(self, what=None):
            """PAD-2580: the chat's vote: what the game does (game_start, ball_start, ball_end, game_end), or a tick."""
            c = self.pad_chat
            if c is None:
                return
            try:
                c.tick() if what is None else c.event(what)
            except Exception:
                log("chat: %s" % traceback.format_exc())

        def pad_feed(self, what, player=0, ball=0):
            """PAD-2101: the score feed's view of the game (make_feed), when scorefeed.cfg asks for it."""
            fd, bd, rl = _state.get("feed"), _state.get("boards"), _state.get("room")
            if rl is not None and what in ("game_start", "game_end"):       # PAD-2529
                (rl.game if what == "game_start" else rl.over)()
            if what != "tick":
                self.pad_vote(what)
            if fd is None and bd is None:
                return
            try:
                g = self.game
                sc, n = _all_scores(g), len(_items(getattr(g, "players", None)))
                if bd is not None:                          # PAD-2293
                    if what == "game_start":
                        bd.game_start(COOP["game"], COMP["game"])
                    elif what == "game_end":
                        bd.game_end(sc, n, PRACTICE["game"] is not None)
                    else:
                        bd.read(sc, n)
                if fd is None:
                    if what == "ball_start":
                        self.pad_feed_ball_over = False
                    return
                if what == "game_start":
                    fd.game_start()
                    fd.coop = COOP["game"]                  # PAD-2137: "cooperation" / "team" with 2+ players
                    fd.comp = COMP["game"]                  # PAD-2131: "competition"
                elif what == "ball_start":
                    fd.ball_start(player, to_int(str(ball), 0), sc, n)
                elif what == "ball_end":
                    if not getattr(self, "pad_feed_ball_over", False):     # a tilt's ball ends by both events
                        self.pad_feed_ball_over = True
                        fd.ball_end(sc, n)
                elif what == "game_end":
                    fd.game_end(sc, n)
                else:
                    fd.tick(sc, n)
                    fd.modes([m["name"] for m in self.pad_modes if m["running"] and not m["carried"]])     # PAD-2633
                if what == "ball_start":
                    self.pad_feed_ball_over = False
            except Exception:
                log("score feed: %s: %s" % (what, traceback.format_exc()))

        def pad_trace_ball(self):
            """The input trace's ball end, once a ball (a tilt's ball ends by both events)."""
            tr = _state["trace"]
            if tr is None or getattr(self, "pad_ball_over", True):
                return
            self.pad_ball_over = True
            try:
                tr.ball_end(_player_index(self.game) + 1, _all_scores(self.game))
            except Exception:
                log("input trace: the ball's end: %s" % traceback.format_exc())

        def evt_tilt(self, slam=None):
            if _state.get("room") is not None:
                _state["room"].tilt()                       # PAD-2529
            self.pad_stop_all("slam tilt" if slam else "tilt", ball=not slam)

        def evt_game_ending(self):
            self.pad_game_on = False
            self.ip_resume("the game ended")            # PAD-2164
            self.pad_stop_all("the game ended")         # PAD-2137: a mode's end counts go in the report
            self.blocks.game_end()                      # PAD-2133: the last player's saved values
            self.pad_coop_scores()
            self.pad_feed("game_end")
            self.st_game_end()                          # PAD-2367: before the game type is forgotten
            self.pr_game_end()                          # PAD-2132: after the feed, which posts no practice game
            if COOP["game"]:
                try:
                    COOP["result"] = coop_result(COOP["game"], self.co_sc[:self.co_n], self.co_n)
                    CARDS["queue"] = award_cards(self.co_sc, self.co_n) if COOP["result"] is not None else []   # PAD-2496
                    if COOP["result"] is None:
                        log("co-op: game over - one player: no team result")
                except Exception:
                    log("co-op: the game's result: %s" % traceback.format_exc())
            tr = _state["trace"]
            if tr is not None:
                try:
                    self.pad_trace_ball()
                    tr.game_over(_all_scores(self.game))
                except Exception:
                    log("input trace: the game's end: %s" % traceback.format_exc())

        # ------------------------------------------------------------ switches
        def pad_playing(self):
            g = self.game
            if not self.ball_live or getattr(g, "game_tilted", False) or g.current_player() is None:
                return False
            sm = getattr(g, "service_mode", None)
            return not (sm is not None and sm in g.modes)

        def pad_swallow(self, sw):
            return True if self.pad_video is not None else None     # True: SwitchStop, the game's modes never see it

        # PAD-2369: an open menu's buttons (True: SwitchStop, the game's modes never see it)
        def pad_menu_down(self, sw):
            try:
                return True if self.blocks.menu_down(sw.name) else None
            except Exception:
                log("menu button failed: %s" % traceback.format_exc())

        def pad_menu_up(self, sw):
            return True if self.blocks.menu_up(sw.name) else None

        def pad_menu_hold(self, m, on):
            """The ball kept where it is while a menu is up: every eject waits, as with hold_ball."""
            if on and self.mix.hold_m is None:
                self.mix.hold(m, True)
                self.menu_mix = self.mix.hold_m is not None
            elif not on and self.menu_mix:
                self.menu_mix = False
                if self.mix.hold_m is not None:
                    self.mix.release("the menu closed")

        def pad_flips(self):
            """The flippers off while a mode's blocks (or a held menu) want them off, and back after; a video mode,
            the practice menu, a tilt and the ball's end have the last word."""
            want, now = self.blocks.flippers_off() and self.pad_playing(), time.time()
            if not want and not self.flips_off:
                return
            if self.pad_video is not None:          # it turns them off, and on as it ends
                self.flips_video = True
                return
            try:
                if want:
                    again = self.flips_video or (getattr(self.game, "flippers_enabled", None) is True
                                                 and now - self.flips_at >= 0.25)
                    if not self.flips_off or again:
                        self.flips_at = now
                        self.game.enable_flippers(False)
                        if not self.flips_off:
                            log("blocks: the flippers are off")
                elif self.pad_playing() and not PRACTICE["flip_off"]:
                    self.game.enable_flippers(True)
                    log("blocks: the flippers are on")
            except Exception:
                log("blocks: the flippers would not switch: %s" % traceback.format_exc())
            self.flips_off, self.flips_video = want, False

        def pad_block_clip(self, m, name, loop):
            """A blocks mode's own clip (or picture) over the whole screen; None: off. True when it is up."""
            self.block_clip = None
            if name is None or unity_client(self.game) is not None:
                return False
            path = os.path.join(m["dir"], name)
            try:
                dmd = AV.dmd_of(self.game)
                if name.lower().endswith((".png", ".jpg", ".jpeg")):
                    f = dmd.Animation().load(path).frames[0]
                    W, H = _display_size(self.game)
                    lay = self._pad_place(dmd, dmd.FrameLayer(opaque=False, frame=f), (0, 0, 100, 100), W, H,
                                          f.width, f.height, frame=f)
                    until = 0.0
                else:
                    lay = self._pad_movie(dmd, path, loop, (0, 0, 100, 100))
                    secs = 0 if loop else getattr(dmd, "movie_secs", lambda p: AV.movie_facts(p)[2])(path)
                    until = time.time() + secs if secs > 0 else 0.0
            except Exception:
                log("%s: clip %s failed: %s" % (m["name"], name, traceback.format_exc()))
                return False
            self.block_clip = (m, lay, until)
            return True

        def pad_over(self):
            """What a blocks mode has over the screen: (its key, the layers), or (None, [])."""
            b = self.blocks
            menu, gauge, clip = b.menu_view(), b.gauge, self.block_clip
            vote = self.pad_vote_layer()                    # PAD-2580
            if menu is None and gauge is None and clip is None and vote is None:
                return None, []
            key = (menu, None if gauge is None else (gauge[0]["file"],) + gauge[1:], None if clip is None else id(clip[1]),
                   None if vote is None else id(vote))
            if key == self.over_key:
                return key, None
            layers = [] if clip is None else [clip[1]]
            for boxes in over_boxes(menu, gauge, _display_size(self.game)[1]):
                layers.append(self.pad_boxes(boxes))
            return key, layers + ([vote] if vote is not None else [])

        def pad_vote_layer(self):
            """The chat's vote, when it stands on the runtime's own layer (The Big Lebowski shows it over the display)."""
            return self.pad_chat.glass.layer if self.pad_chat is not None else None

        def pad_boxes(self, boxes):
            return boxes_layer(self.game, boxes)

        def pad_over_draw(self):
            """The layers of pad_over on the runtime's own."""
            key, layers = self.pad_over()
            if key is None:
                self.over_key = self.over_layer = self.over_base = None
                return
            if layers is None:
                if self.layer is self.over_base and self.over_layer is not None:
                    self.layer = self.over_layer
                    return
                layers = self.over_parts
            self.over_key, self.over_parts, self.over_base = key, layers, self.layer
            W, H = _display_size(self.game)
            self.layer = self.over_layer = self.pad_dmd().GroupedLayer(
                W, H, ([self.layer] if self.layer is not None else []) + layers, opaque=False)

        def pad_dmd(self):
            return AV.dmd_of(self.game)

        def pad_switch(self, sw):
            if self.pad_video is not None:          # PAD-1675: the ball is held; the buttons are the video mode's
                return None
            if self.blocks.menu_takes(sw.name):     # PAD-2369: it moves the menu
                return None
            try:
                if self.pad_playing():
                    now = time.time()
                    if IDLE["on"] and is_playfield(sw.name):          # PAD-2164: play: the clock starts again
                        IDLE["last"] = now
                        self.ip_resume("a switch: %s" % sw.name)
                    if not self.valid_seen and is_playfield(sw.name):
                        self.valid_seen = True
                        self.pad_event("valid_playfield")
                    ran = dict((m["file"], m["running"]) for m in self.pad_modes)
                    self.pad_ball_at(sw.name)                          # PAD-2367: a start waiting for a ball here
                    for m in self.pad_modes:
                        if m["running"]:
                            if self.blocks.shot(m, sw.name) or not m["running"]:      # PAD-2495: its code took it
                                continue
                            self.pad_running_switch(m, sw.name)
                            value = self.pad_value(m, sw.name)
                            if value is not None:
                                self.pad_shot(m, sw.name, value)
                            self.pad_penalty(m, sw.name)
                            if m["running"] and sw.name in m.get("end_shots", ()):
                                self.pad_stop(m, "end shot %s" % sw.name)
                            continue
                        self.pad_combo(m, sw.name, now)
                        also = self.pad_also(m, sw.name)
                        if not m["running"] and sw.name in m["start"]:
                            self.pad_fire(m, "start switch %s hit" % sw.name, switch=True)
                        elif also and not m["running"] and m["hits"] >= self.pad_need(m):
                            self.pad_fire(m, "start_also met on %s" % sw.name, switch=True, count=False)
                    if self.blocks.modes:            # PAD-2039: shot, switch and combo blocks, the lit switch
                        self.blocks.switch(sw.name, ran)
                    if self.sel_want:
                        self.pad_select(sw.name)
            except Exception:
                log("switch %s failed: %s" % (getattr(sw, "name", sw), traceback.format_exc()))
            return None             # SwitchContinue: the game's own modes still see the switch

        # ------------------------------------------------------------ start rules (PAD-1424)
        def pad_takes_place(self, name):
            """PAD-2487: whether a mode of ours that may start now does so in the place of the game's *name*."""
            n = name.lower()
            if any(n in m.get("in_place_of", ()) and not m["running"] and not self.pad_blocked(m, busy=False)
                   for m in self.pad_modes):
                return True
            return self.blocks.takes_place(n)

        def pad_blocked(self, m, busy=True):
            """Why m may not start (or count toward a start) now, or None: start_once, and
            Spike 2's start_max, cooldown and start_needs (PAD-1508)."""
            hold = week_hold(m["name"]) if PRACTICE["game"] is None else None     # PAD-2629; practice is no board run
            if hold:
                return hold
            if m.get("once") == "ball" and m.get("ran_ball"):
                return "already ran this ball (start_once)"
            if m.get("once") == "game" and m.get("ran_game"):
                return "already ran this game (start_once)"
            if m.get("start_max") and m.get("runs_game", 0) >= m["start_max"]:
                return "started %d time(s) this game, its start_max" % m["runs_game"]
            if m.get("cooldown") and m.get("ended_at"):
                left = m["cooldown"] - (time.time() - m["ended_at"])
                if left > 0:
                    return "cooling down, %d s left" % int(left + 0.999)
            if m.get("needs"):
                n = m.get("needs_mode")
                if n is None:
                    return "start_needs names no mode of ours"
                if not (n.get("ran_ball") if m.get("needs_ball") else n.get("ran_game")):
                    return "%s has not run this %s (start_needs)" % (n["name"], "ball" if m.get("needs_ball") else "game")
            if m.get("inside"):
                p = m.get("inside_mode")
                if p is None:
                    return "inside names no mode of ours"
                if not p["running"]:
                    return "it runs inside %s, which is not running" % p["name"]
            if busy:                               # PAD-2487
                n = self.holds.busy(m)
                if n:
                    return "the game's %s is running" % n
            return None

        def pad_in_place(self, mode):
            """in_place_of (PAD-1508): the game is starting one of its modes; a mode of ours that
            takes its place starts instead, and the game's is not added.  True when taken."""
            name = type(mode).__name__.lower()
            for m in self.pad_modes:
                if name not in m.get("in_place_of", ()) or m["running"]:
                    continue
                if not self.pad_playing():
                    return False
                no = self.pad_blocked(m, busy=False)
                if no:
                    log("%s: the game's %s started as it always does - ours not started (%s)" % (m["name"], type(mode).__name__, no))
                    return False
                log("%s: the game's %s held off - ours starts in its place" % (m["name"], type(mode).__name__))
                self.pad_earned(m, "in the place of %s" % type(mode).__name__, picked=True)
                return True
            return False

        def pad_also(self, m, name):
            """start_also (PAD-1508): a hit of one of its lines' switches counts, any order."""
            hit = False
            for i, a in enumerate(m.get("start_also", ())):
                if name in a["switches"] and a["got"] < a["count"] and not m["running"]:
                    why = self.pad_blocked(m)
                    if why:
                        log("%s: start_also %s not counted - %s" % (m["name"], name, why))
                        return False
                    a["got"] += 1
                    hit = True
                    log("%s: start_also %d, %s: %d of %d" % (m["name"], i + 1, name, a["got"], a["count"]))
            return hit

        def pad_fire(self, m, why, switch=False, count=True):
            """A start rule fired for m: one more toward its start_count."""
            if m["running"] or m.get("pending") or not self.pad_playing():
                return
            no = self.pad_blocked(m)
            if no:
                log("%s: %s - not counted (%s)" % (m["name"], why, no))
                return
            need = self.pad_need(m)
            if count and m["hits"] < need:
                m["hits"] += 1
                log("%s: %s (%d of %d)" % (m["name"], why, m["hits"], need))
            if m["hits"] >= need:
                waiting = [a for a in m.get("start_also", ()) if a["got"] < a["count"]]
                if switch and waiting:
                    log("%s: start shots made - waiting for %d start_also line(s)" % (m["name"], len(waiting)))
                    return
                self.pad_earned(m, why)

        def pad_select(self, name=None):
            """PAD-2493: starts_on = select: the modes whose start was just earned (by a hit of *name*), in a list to
            pick from. One that cannot open leaves their counts met: the next hit asks again."""
            want, self.sel_want = self.sel_want, []
            items = []
            for m, why in want:
                no = "it is running" if m["running"] else "it waits for its ball" if m.get("pending") else self.pad_blocked(m)
                if no:
                    log("mode list: %s is not listed: %s" % (m["name"], no))
                elif len(items) < SELECT_MAX:
                    items.append((m, why))
            if not items:
                return
            busy = next((m["name"] for m in self.pad_modes if m["running"]), None)
            no = ("a menu is up" if self.blocks.menu is not None else "a video mode plays" if self.pad_video is not None
                  else "no ball is in play" if not self.pad_playing() else "%s is running" % busy if busy else None)
            if no:
                log("mode list: not opened (%s): %s" % (no, ", ".join(m["name"] for m, _w in items)))
                return
            m = items[0][0]
            held = name in m["select_hold"] and _balls_in_play(self.game) <= 1
            title = next((x["select_title"] for x, _w in items if x["select_title"]), "CHOOSE A MODE")
            log('mode list: "%s" open on %s: %s (%s)' % (title, name or "-", ", ".join(x["name"] for x, _w in items),
                                                       "the ball held, the flippers off" if held else "the flippers still flip"))

            def done(at):
                got, why = items[at]
                log("mode list: %s picked" % got["name"])
                for x, _w in items:
                    x["hits"] = 0
                    for a in x.get("start_also", ()):
                        a["got"] = 0
                self.pad_earned(got, why, picked=True)
            rows = [x["title"] or x["name"] for x, _w in items]
            # title.cfg's title is every mode's: rows that read the same say the modes' names
            rows = [x["name"] if rows.count(r) > 1 else r for r, (x, _w) in zip(rows, items)]
            self.blocks.list_open(m, title, rows, SELECT_RGB,
                                  m["select_buttons"], SELECT_HELD if held else SELECT_SECONDS, held, done)

        def pad_carry(self, m):
            """PAD-2493: ends_on = clock: the ball is over and m is not. Its clock runs on; its lights, music, picture
            and panel leave the bonus to the game and come back with the player's next ball."""
            m["carried"] = True
            m["mb_served"] = False                  # it comes back with one ball
            if m.get("ball_save") and not m.get("mb_balls"):
                self.pad_ball_save_off(m)
            if self.blocks.menu is not None and self.blocks.menu["m"] is m:
                self.blocks.menu_end()
            self.mix.stopped(m)
            self.pad_lamps(m, False)
            self.pad_music(m, False)
            self.pad_media(m, False)
            self.pad_unhold(m)
            log("%s: the ball ended and it runs on, %d s left (ends_on = clock)" % (m["name"], int(m["left"] + 0.999)))

        def pad_carry_on(self):
            """The next ball: a mode carried over goes on, or ends with another player up."""
            for m in self.pad_modes:
                if not m["carried"]:
                    continue
                up = _player_index(self.game)
                if up != m["run_player"]:
                    self.pad_stop(m, "player %d is up" % (up + 1))
                    continue
                m["carried"] = False
                log("%s: goes on in the new ball, %d s left" % (m["name"], int(m["left"] + 0.999)))
                self.mix.sound_tick(time.time())
                self.pad_music(m, True)
                self.pad_media(m, True)
                self.pad_lamps(m, True)
                self.shown = m
                self.pad_draw()

        def pad_earned(self, m, why, picked=False):
            """PAD-2367: m's start is earned: it starts now, or with start_at when a ball next hits one of its switches."""
            if m.get("select") and m.get("select_buttons") and not picked:       # PAD-2493: once every mode has had its look
                if not any(x is m for x, _w in self.sel_want):
                    self.sel_want.append((m, why))
                return
            if not m.get("start_at"):
                self.pad_start(m)
                return
            if m.get("pending"):
                return
            m["pending"], m["pending_side"] = why, self.pad_side_key()
            m["hits"] = 0
            for a in m.get("start_also", ()):
                a["got"] = 0
            log("%s: start (%s) waits for a ball on %s" % (m["name"], why, " ".join(m["start_at"])))

        def pad_ball_at(self, name):
            """PAD-2367: switch *name* hit: the starts waiting for a ball there. One is only for who earned it."""
            for m in self.pad_modes:
                if not m.get("pending") or m["running"] or name not in m.get("start_at", ()):
                    continue
                why, side, up = m["pending"], m["pending_side"], self.pad_side_key()
                m["pending"] = None
                if side != up:
                    log("%s: start (%s) dropped: %s earned it, %s is up" % (m["name"], why, _who(side), _who(up)))
                    continue
                n = self.holds.busy(m)                             # PAD-2487: it goes on waiting
                if n:
                    m["pending"] = why
                    log("%s: a ball on %s - it waits on: the game's %s is running" % (m["name"], name, n))
                    continue
                log("%s: a ball on %s - it starts here" % (m["name"], name))
                self.pad_start(m)

        def pad_event(self, ev):
            """start_on: ball_start, first_ball, last_ball, valid_playfield, ball_saved, extra_ball,
            multiball_end."""
            log("game event %s" % ev)
            over = [m for m in self.pad_modes if m["running"] and m.get("end_event") == ev]        # PAD-2493
            for m in over:
                self.pad_stop(m, "game event %s" % ev)
            for m in self.pad_modes:
                if m not in over and ev in m.get("start_on", ()):
                    self.pad_fire(m, "start_on %s" % ev)

        def pad_combo(self, m, name, now):
            combo = m.get("combo") or []
            if len(combo) < 2 or m["running"]:
                return
            if m["combo_at"] > 0 and m["combo_seconds"] > 0 and now - m["combo_time"] > m["combo_seconds"]:
                m["combo_at"] = 0
            if combo[m["combo_at"]] == name:
                m["combo_at"] += 1
                m["combo_time"] = now
            elif combo[0] == name:
                m["combo_at"], m["combo_time"] = 1, now
            if m["combo_at"] >= len(combo):
                m["combo_at"] = 0
                self.pad_fire(m, "start_combo made")

        def pad_rules(self, now):
            """Ten times a second in a ball: the score, extra balls, the balls in play (a
            multiball's end) and the game's running modes (start_after)."""
            if not self.pad_playing() or now - self.rules_at < 0.1:
                return
            self.rules_at = now
            g = self.game
            player = self.pad_side_key()           # PAD-2137: in co-op and teams the side, by its total
            score = self.pad_side_score() if any(m.get("start_score", 0) > 0 for m in self.pad_modes) else 0
            if COOP["game"]:
                self.pad_coop_scores()
            for m in self.pad_modes:
                if m.get("start_score", 0) > 0 and score >= m["start_score"] and player not in m["score_fired"] \
                        and not self.holds.busy(m):
                    m["score_fired"].add(player)
                    self.pad_fire(m, "start_score %d reached (%d%s)" % (
                        m["start_score"], score, (", side %d's total" % self.pad_side()) if COOP["game"] else ""))
            extra = _extra_balls(g)
            if extra >= 0:
                if self.extra_seen >= 0 and extra > self.extra_seen:
                    self.pad_event("extra_ball")
                self.extra_seen = extra
            in_play = _balls_in_play(g)
            if in_play > 1:
                if not self.mb_since:
                    self.mb_since = now
                if now - self.mb_since >= 0.5:
                    self.mb_was = True
            else:
                self.mb_since = 0.0
                if self.mb_was and in_play >= 0 and not self.holds.any_multiball():
                    self.mb_was = False
                    self.pad_event("multiball_end")
            for m in self.pad_modes:                                   # PAD-2487
                if m["running"] and m["game_modes"] == "end":
                    n = self.holds.busy(m)
                    if n:
                        self.pad_stop(m, "the game's %s started" % n)
            wizards = any(m.get("all") for m in self.pad_modes)        # PAD-2367
            if not wizards and not any(m.get("start_after") for m in self.pad_modes):
                return
            running = set(n.lower() for n in _running_modes(g, self))
            if wizards:
                self.pad_all_rules(running, now)
            if self.last_running is not None:
                for ended in sorted(self.last_running - running):
                    for m in self.pad_modes:
                        if ended in m["start_after"] or "any" in m["start_after"]:
                            self.pad_fire(m, "start_after %s ended" % ended)
            self.last_running = running

        # ------------------------------------------------------------ wizard modes (PAD-2367)
        def pad_all_got(self, m):
            """How many of m's start_all modes the player up (or their side) has played."""
            return len(m.get("all_got", {}).get(self.pad_side_key(), ()))

        def pad_all_rules(self, running, now):
            """The game's modes that started or ended since the last look, against every start_all list."""
            was, self.all_running = self.all_running, running
            if was is None:
                return
            for name in sorted(was - running):
                for m in self.pad_modes:
                    if m.get("prog_lit") == name:
                        m["prog_lit"] = None
                        self.pad_prog_board(m, "%s ended" % name)
            if was - running:                                          # PAD-2487: one that waited for the game's to end
                for m in self.pad_modes:
                    self.pad_all_check(m)
            side = self.pad_side_key()
            for name in sorted(running - was):
                for m in self.pad_modes:
                    if name not in m.get("all", ()) or name in m["all_got"].get(side, ()):
                        continue
                    m["all_got"].setdefault(side, set()).add(name)
                    log("%s: %s played %s - %d of %d (start_all)" % (
                        m["name"], _who(side), name, len(m["all_got"][side]), m["all_need"]))
                    if any(p[0] == name for p in m["progress"]):
                        m["prog_lit"] = name
                    self.pad_all_check(m)

        def pad_all_check(self, m):
            n = self.pad_all_got(m)
            if not m.get("all") or n < m["all_need"] or m["running"] or m.get("pending"):
                return
            no = self.pad_blocked(m)
            if no:
                log("%s: its start_all modes are played - not started (%s)" % (m["name"], no))
                return
            self.pad_earned(m, "%d of its %d start_all modes played" % (n, len(m["all"])))

        def pad_all_ball(self):
            """A ball starts: the board of a player who has some of the modes, and a wizard mode still owed."""
            for m in self.pad_modes:
                m["prog_lit"], m["prog_until"] = None, 0.0
                if m.get("all") and self.pad_all_got(m):
                    self.pad_prog_board(m, "ball start")
                    self.pad_all_check(m)

        def pad_prog_board(self, m, why):
            if not (m["progress"] or m["prog_pic"]) or m["running"] or unity_client(self.game) is not None:
                return
            m["prog_until"] = time.time() + m["prog_secs"]
            log("%s: progress board for %d s (%s): %d of %d" % (
                m["name"], m["prog_secs"], why, self.pad_all_got(m), m["all_need"]))
            self.pad_draw()

        def pad_board_up(self):
            """The mode whose progress board is on the screen now, or None."""
            if any(m["running"] for m in self.pad_modes):
                return None
            now = time.time()
            for m in self.pad_modes:
                if m.get("prog_until", 0.0) > now and not set(m["all"]) & (self.all_running or set()):
                    return m
            return None

        def pad_board_layer(self, m):
            """The board: progress_picture, then each mode's lit or unlit picture over it."""
            dmd = AV.dmd_of(self.game)
            got = m["all_got"].get(self.pad_side_key(), ())
            want = [(m["prog_pic"], m["prog_at"])] if m["prog_pic"] else []
            for name, lit, unlit, at in m["progress"]:
                pic = lit if name in got else unlit
                if pic:
                    want.append((pic, at or m["prog_at"]))
            sw, sh = _display_size(self.game)[0], _display_size(self.game)[1]
            out = []
            for pic, at in want:
                if (pic, at) not in m["prog_layers"]:
                    lay = None
                    try:
                        f = dmd.Animation().load(os.path.join(m["dir"], pic)).frames[0]
                        lay = self._pad_place(dmd, dmd.FrameLayer(opaque=False, frame=f), at, sw, sh,
                                              f.width, f.height, frame=f)
                    except Exception:
                        log("%s: progress picture %s failed: %s" % (m["name"], pic, traceback.format_exc()))
                    m["prog_layers"][(pic, at)] = lay
                if m["prog_layers"][(pic, at)] is not None:
                    out.append(m["prog_layers"][(pic, at)])
            return dmd.GroupedLayer(sw, sh, out, opaque=False) if out else None

        def pad_start(self, m):
            if m.get("all") and self.pad_all_got(m) >= m["all_need"]:      # PAD-2367: they start again from none
                m["all_got"][self.pad_side_key()] = set()
            self.blocks.list_close("%s starts" % m["name"])            # PAD-2493
            m["carried"] = False
            m["hits"], m["running"], m["made"], m["total"] = 0, True, 0, 0
            m["pending"], m["mb_told"] = None, False                   # PAD-2367
            self.holds.begin(m)                                        # PAD-2487
            m["combo_at"], m["ran_ball"], m["ran_game"] = 0, True, True
            m["runs_game"] = m.get("runs_game", 0) + 1
            for a in m.get("start_also", ()):
                a["got"] = 0
            for a in m.get("sound_at", ()):
                a["done"] = False
            self.pad_levels(m)                     # PAD-2130: the player up's handicap and the difficulty
            m["left"] = float(m["seconds"])
            if m.get("blocks") is not None:        # PAD-2039: a run starts with its own title and music
                m["title"], m["music"] = m["title0"], m["music0"]
            self.pad_end_clip_off("a mode started")            # PAD-2492
            if m.get("by_mode"):                               # PAD-2492: the music mode in use as it starts
                m["by_now"] = m["by_mode"].get(SND["mode"], {}) if snd_rows_on() else {}
                m["music"] = m["by_now"].get("music") or m["cfg"].get("music", "")
                if m["by_now"]:
                    log("%s: music mode %d: %s" % (m["name"], SND["mode"], ", ".join(
                        "%s %s" % kv for kv in sorted(m["by_now"].items()))))
            m["run_player"], m["run_at"] = _player_index(self.game), time.time()     # PAD-2293
            cards_count("modes_started", m["run_player"])                  # PAD-2496
            log("%s: STARTED (%s)%s" % (m["name"], ("%d s" % m["seconds"]) if m["seconds"] > 0 else "until the ball ends",
                                        (" for side %d, start %d this game" % (self.pad_side(), m["runs_game"]))
                                        if COOP["game"] else ""))
            self.blocks.bot_log(m, "START (%d s)" % m["seconds"])
            m["end_why"] = None
            self.pad_online(m, "start")                # PAD-2137
            self.mix.started(m)                        # PAD-2367: before its own sounds
            self.pad_sound(m, "sound_start")
            m.update(mb_served=False, mb_at=0.0, one_since=0.0, added=0)
            self.pad_music(m, True)
            self.pad_media(m, True)
            self.pad_lamps(m, True)
            self.pad_coil(m, "coil_start")
            if m.get("hold_on") == "start":
                self.pad_hold(m)
            if m.get("ball_save"):
                self.pad_ball_save(m, m["ball_save"])
            if m.get("mb_balls") and not m.get("mb_on"):
                self.pad_multiball(m)
            self.shown = m
            if m.get("vmode") and not m["vmode"].get("err") and self.pad_video is None:   # PAD-1675
                self.mix.release("a video mode starts")     # PAD-2367: the video mode holds the ball itself
                try:
                    play = PV.play_class(self)(self, m, log)
                    if play.begin():
                        self.pad_video = play
                except Exception:
                    log("%s: the video mode failed to start: %s" % (m["name"], traceback.format_exc()))
                    self.pad_video = None
            if m.get("blocks") is not None:
                self.blocks.started(m)
            self.pad_draw()

        # ------------------------------------------------------------ handicap and difficulty (PAD-2130)
        def pad_need(self, m):
            """The start count for the player up."""
            b = m.get("base") or {}
            n = b.get("start_count", m["start_count"])
            if n <= 1 or m.get("hc_off"):
                return n
            p = _player_index(self.game)
            h, d = level_of(p)
            return ability_scale(level_scale(n, h, d, True), ability_of(p), True)       # PAD-2496

        def pad_levels(self, m):
            """Scale m's clock, shots to finish and ball saves for the player up, from the values as written."""
            b = m.get("base")
            if not b:
                return
            for k in ("seconds", "complete", "ball_save", "mb_save"):
                m[k] = b[k]
            p = _player_index(self.game)
            ab = ability_of(p)                              # PAD-2496
            if not (LEVELS["hc_on"] or LEVELS["df_on"]) or m.get("hc_off"):
                self.pad_ability(m, ab)
                return
            h, d = level_of(p)
            m["seconds"] = level_scale(b["seconds"], h, d)
            m["complete"] = level_scale(b["complete"], h, d, True)
            m["ball_save"] = min(120, level_scale(b["ball_save"], h, d))
            m["mb_save"] = min(120, level_scale(b["mb_save"], h, d))
            log('"%s": player %d handicap %+d, difficulty %s: %d s (%d), shots to finish %d (%d), starts %d (%d), '
                'ball save %d s (%d), multiball save %d s (%d)' % (
                    m["name"], p + 1, h, DF_NAMES[d], m["seconds"], b["seconds"], m["complete"], b["complete"],
                    self.pad_need(m), b["start_count"], m["ball_save"], b["ball_save"], m["mb_save"], b["mb_save"]))
            self.pad_ability(m, ab)

        def pad_ability(self, m, ab):
            """PAD-2496: the player's character changes the mode that starts. use_handicap = no keeps its time and shots."""
            if ab == "none":
                return
            if not m.get("hc_off"):
                m["seconds"], m["complete"] = ability_scale(m["seconds"], ab), ability_scale(m["complete"], ab, True)
            if ab == "mode_save":
                m["ball_save"] = max(CH_SAVE, m["ball_save"])
            log('"%s": %s (%s): %d s, shots to finish %d, ball save %d s' % (
                m["name"], character_of(_player_index(self.game))[0], ab, m["seconds"], m["complete"], m["ball_save"]))

        # PAD-1675: what a video mode's play asks of the runtime
        def pad_award_points(self, points):
            return pad_award(self.game, points)

        def pad_snd(self):
            return _sound(self.game)

        def pad_show_play(self, play):
            """The video mode *play* on the screen, or (None) nothing of one any more."""
            self.layer = play.layer if play is not None else None
            vote = self.pad_vote_layer() if AV.on(self.game) is None else None        # its player has the clip to itself
            if vote is not None and self.layer is not None:                           # PAD-2580
                had = getattr(self, "pad_play_vote", None)
                if had is None or had[0] is not self.layer or had[1] is not vote:
                    W, H = _display_size(self.game)
                    had = self.pad_play_vote = (self.layer, vote, self.pad_dmd().GroupedLayer(W, H, [self.layer, vote],
                                                                                             opaque=False))
                self.layer = had[2]

        def pad_register_file(self, m, name, music=False):
            snd = _sound(self.game)
            key = "pad_%s_%s" % ("music" if music else "sound", name)
            known = getattr(snd, "music" if music else "sounds", {}) or {}
            if key not in known:
                path = os.path.join(m["dir"], name)
                if music:
                    snd.register_music(key, path)
                else:
                    snd.register_sound(key, path)
            return key

        def pad_value(self, m, name):
            """What a hit of name pays while m runs, or None when it does not score: the first
            shot_points line holding it, else points when it is in shots (PAD-1508)."""
            for sws, pts in m.get("shot_points", ()):
                if name in sws:
                    return pts
            return m["points"] if name in m["shots"] else None

        def pad_penalty(self, m, name):
            """penalty (PAD-1508): a hit that does not score takes points away, never below 0."""
            if self.pad_value(m, name) is not None:
                return
            for sws, pts in m.get("penalty", ()):
                if name in sws:
                    have = pad_score(self.game) or 0
                    take = min(pts, have)
                    got = pad_award(self.game, -take) if take > 0 else 0
                    m["total"] += got
                    log("%s: penalty shot %s: %d (asked %d), score %s" % (m["name"], name, got, pts, pad_score(self.game)))
                    return

        def pad_shot(self, m, name, value=None):
            value = m["points"] if value is None else value
            pts = value * (m["made"] + 1) if m.get("ladder_rising") else value
            got = pad_award(self.game, pts)
            m["made"] += 1
            m["total"] += got
            log("%s: shot %d%s on %s: %d points (player score %s)" % (
                m["name"], m["made"], (" of %d" % m["complete"]) if m["complete"] > 0 else "", name, got,
                pad_score(self.game)))
            self.pad_online(m, "shot", name)           # PAD-2137
            if not m.get("shot_every") or m["made"] % m["shot_every"] == 0:
                self.pad_sound(m, "sound_shot")
            self.pad_coil(m, "coil_shot")
            if m.get("hold_on") == "shots":
                self.pad_hold(m)
            self.shown = m
            if m.get("blocks") is not None:
                self.blocks.any_shot(m, name)
                if not m["running"]:
                    return
            if m["complete"] > 0 and m["made"] >= m["complete"]:
                bonus = pad_award(self.game, m["complete_points"]) if m["complete_points"] > 0 else 0
                m["total"] += bonus
                log("%s: COMPLETED, bonus %d, mode total %d" % (m["name"], bonus, m["total"]))
                self.pad_sound(m, "sound_complete")
                self.pad_coil(m, "coil_complete")
                m["end_why"] = "completion"
                self.pad_stop(m, "")
                return
            self.pad_draw()

        def pad_stop(self, m, why):
            if not m["running"]:
                return
            result = None
            if self.pad_video is not None and self.pad_video.m is m:     # PAD-1675: from outside, or its own end
                play, self.pad_video = self.pad_video, None
                play.finish(why or "the mode ended", why not in ("won", "lost"))
                self.pad_show_play(None)
                if why in ("won", "lost") and m.get("blocks") is not None:       # PAD-2369: played to its end
                    result = (why == "won",) + tuple(play.result)
            m["running"] = m["carried"] = False
            self.holds.over(m)                    # PAD-2487
            m["ended_at"] = time.time()           # cooldown (PAD-1508)
            ow = m.get("end_why") or why or ""      # PAD-2137: online won / end
            won = (ow in ("completion", "won") or ow.startswith("end shot") or
                   (ow == "time ran out" and not m.get("end_shots") and m.get("complete", 0) <= 0))
            if won:
                self.pad_online(m, "won")
                cards_count("modes_won", m.get("run_player", 0))           # PAD-2496
            cards_count("mode_points", m.get("run_player", 0), max(0, m["total"]))
            self.pad_online(m, "end")
            m["end_why"] = None
            if st_counts(m):                      # PAD-2367: the player's best run of the game
                k = (m["file"], m.get("run_player", 0))
                TYPES["best"][k] = max(TYPES["best"].get(k, 0), int(m["total"]))
            for x in self.pad_modes:              # a mode inside this one ends with it (PAD-1508)
                if x.get("inside_mode") is m and x["running"]:
                    self.pad_stop(x, "the mode it runs inside ended")
            if why:
                log("%s: ended (%s), %d shot(s), total %d" % (m["name"], why, m["made"], m["total"]))
                self.pad_sound(m, "sound_end")
            self.blocks.bot_log(m, "END (%s): %d shots, total %d" % (ow or "completed", m["made"], m["total"]))
            if m.get("blocks") is not None:
                if result is not None:
                    self.blocks.video_done(m, *result)
                self.blocks.ended(m, ow)
            if _state.get("feed") is not None:     # PAD-2750
                _state["feed"].result(m["name"], m.get("run_player", 0) + 1, m["total"], won)
            self.pad_board(m, won)
            self.mix.stopped(m)                    # PAD-2367
            self.pad_lamps(m, False)
            self.pad_music(m, False)
            self.pad_media(m, False)
            self.pad_end_clip(m)                   # PAD-2492
            self.pad_unhold(m)
            if m.get("ball_save") and not m.get("mb_balls"):
                self.pad_ball_save_off(m)
            if self.shown is m:
                self.shown = next((x for x in self.pad_modes if x["running"] and not x["carried"]), None)
            self.pad_draw()

        def pad_board(self, m, won):
            """PAD-2293: the run that just ended, for the board its mode is on."""
            bd = _state.get("boards")
            if bd is None:
                return
            try:
                p = m.get("run_player", 0)
                h, d = level_of(p)
                bd.result(m["name"], p + 1, m["total"], won, time.time() - m.get("run_at", time.time()),
                          "the player has a handicap" if h else "Custom Mode Difficulty is not Medium" if d != DF_MEDIUM else None)
            except Exception:
                log("mode boards: %s" % traceback.format_exc())

        def pad_stop_all(self, why, ball=False):
            """Every mode of ours ends; with *ball* (a ball is over, the game is not) one with ends_on = clock runs on."""
            self.ball_live = False
            self.sel_want = []
            self.blocks.list_close(why)
            for m in self.pad_modes:
                if ball and m["carried"]:
                    continue
                if (ball and m["running"] and m["ends_on"] == "clock" and m["seconds"] > 0 and m["left"] > 0
                        and (self.pad_video is None or self.pad_video.m is not m)):
                    self.pad_carry(m)
                    if self.shown is m:
                        self.shown = None
                    continue
                self.pad_stop(m, why)
            if ball and any(m["carried"] for m in self.pad_modes):
                self.pad_draw()

        # ------------------------------------------------------------ inactivity pauses timers (PAD-2164)
        def ip_tick(self, now):
            if not IDLE["on"]:
                return
            if self.mix is not None and self.mix.hold_m is not None:   # PAD-2367: a mode holds the ball, so no switch can come
                IDLE["last"] = now
                self.ip_resume("a mode holds the ball")
                return
            if IDLE["paused"]:
                if not IDLE["row"] or not self.pad_playing() or _balls_in_play(self.game) > 1:
                    self.ip_resume("the row is Off" if not IDLE["row"] else "no single ball in play")
                return
            if (not IDLE["row"] or not self.pad_playing() or not IDLE["last"] or now - IDLE["last"] < IP_SECONDS
                    or _balls_in_play(self.game) > 1 or now - IDLE.get("tried", 0) < 1.0):
                return
            IDLE["tried"] = now
            try:
                how = idle_pause(self.game, self)
            except Exception:
                log("idle_pause: pause FAIL: %s" % traceback.format_exc())
                how = "ours"
            if how is None:
                return                                  # multiball, or the game's own pause: ask again later
            IDLE["paused"] = how
            log("idle_pause: no switch for %d s - timers paused (%s)" % (IP_SECONDS, {
                "game": "game.pause_timers", "delays": "%d modes' delays" % len(IDLE["held"]),
                "ours": "our clocks only"}[how]))

        def ip_resume(self, why):
            how = IDLE["paused"]
            if not how:
                return
            IDLE["paused"] = None
            try:
                idle_resume(self.game, how)
            except Exception:
                log("idle_pause: resume FAIL: %s" % traceback.format_exc())
            log("idle_pause: timers resume (%s)" % why)

        # ------------------------------------------------------------ time
        def pad_bot(self):
            """PAD-2579: the bot's triggers, in a run Try it watches (padblocks_proc.py bot_asked)."""
            for m, what in self.blocks.bot_asked(1 if self.pad_game_on else 0):
                if what == "stop":
                    self.pad_stop(m, "trigger file")
                    continue
                other = self.holds.busy(m)
                if m["running"]:
                    no = "it is running"
                elif not self.ball_live or self.pad_video is not None:
                    no = "no ball is in play"
                else:
                    no = "the game's %s is running" % other if other else ""
                if no:
                    self.blocks.bot_log(m, "not started: " + no)
                else:
                    self.pad_start(m)

        def mode_tick(self):
            if OWN_LEDS["ctl"] is not None:
                OWN_LEDS["ctl"].tick(time.time())
            try:
                now = time.time()
                dt = 0.0 if self.last_tick is None else min(1.0, now - self.last_tick)
                self.last_tick = now
                if _state.get("feed") is not None:
                    self.pad_feed("tick")
                    self.pad_names(now)                     # PAD-2467
                    self.pad_vote()                         # PAD-2580
                if _state.get("room") is not None:
                    _state["room"].balls(_balls_in_play(self.game))         # PAD-2529
                if self.voices:
                    self.pad_watch_voices()
                self.pad_bot()
                self.pad_rules(now)
                self.pad_character(now)                     # PAD-2496
                self.pad_own_save(now)
                self.mix.sound_tick(now)                    # PAD-2367
                self.mix.ball_tick(now, self.ball_live)
                self.pr_tick(now)                           # PAD-2132
                qh_tick(self.game, now)                        # PAD-2488
                self.ip_tick(now)                           # PAD-2164
                for m in self.pad_modes:
                    if (m["running"] and m["seconds"] > 0 and not (m.get("mb_served") and m.get("mb_on"))
                            and not IDLE["paused"]          # PAD-2164: ours wait with the game's
                            and self.blocks.menu is None):  # PAD-2369: ... and while a menu is up
                        m["left"] -= dt
                        for a in m.get("sound_at", ()):     # PAD-1508: a sound at N seconds left
                            if not a["done"] and a["secs"] < m["seconds"] and m["left"] <= a["secs"]:
                                a["done"] = True
                                log("%s: %d s left - sound_at %s" % (m["name"], a["secs"], a["sound"]))
                                self.pad_sound(m, "sound_at", a["sound"])
                        if m["left"] <= 0:
                            self.pad_stop(m, "time ran out")
                    if m["running"] and not m["carried"]:
                        self.pad_balls_tick(m, now)
                        self.pad_lamps_tick(m, now)
                    held = m.get("held")
                    if held and now >= held[1]:
                        self.pad_unhold(m)
                if self.end_clip is not None and now >= self.end_clip[2]:    # PAD-2492: it has played
                    self.pad_end_clip_off("it has played")
                    self.pad_draw()
                if self.co_banner_until and now >= self.co_banner_until:     # PAD-2137: the banner's 4 s are up
                    self.pad_draw()
                if any(m.get("prog_until") for m in self.pad_modes):         # PAD-2367: a progress board comes or goes
                    self.pad_draw()
                    for m in self.pad_modes:
                        if m.get("prog_until") and now >= m["prog_until"]:
                            m["prog_until"] = 0.0
                if self.unity_again and now >= self.unity_again:
                    self.unity_again = 0.0
                    if not self.unity_sent:                                  # nothing was put up since
                        unity_clear(unity_client(self.game))
                if self.sel_want:                     # PAD-2493: earned by a score, an event or a mode of the game's
                    self.pad_select()
                if not self.blocks.modes and (self.blocks.menu is not None or self.flips_off or self.over_key is not None):
                    self.blocks.menu_tick(now)        # PAD-2493: the mode list, with no mode made of blocks
                    self.pad_flips()
                    self.pad_draw(timer_only=True)
                if self.blocks.modes:                 # PAD-2039
                    self.blocks.paused = bool(IDLE["paused"])
                    self.blocks.tick()
                    self.pad_flips()                                       # PAD-2369
                    if self.block_clip is not None and self.block_clip[2] and now >= self.block_clip[2]:
                        self.blocks.clip_over()
                    if self.over_key is not None or self.blocks.menu is not None or (
                            unity_client(self.game) is None and (self.blocks.gauge or self.block_clip)):
                        self.pad_draw(timer_only=True)
                    if self.panel_key is None and self.shown is not None and self.shown["running"]:
                        self.pad_draw()
                if self.shown is not None and self.shown["running"] and (
                        self.shown["seconds"] > 0 or unity_client(self.game) is not None):
                    self.pad_draw(timer_only=True)
                if self.pad_video is not None:          # PAD-1675: the play's steps and its newest frame
                    play = self.pad_video
                    play.clip_tick()
                    word = play.tick()
                    self.pad_show_play(play)
                    if word:
                        self.pad_stop(play.m, word)
            except Exception:
                log("tick failed: %s" % traceback.format_exc())
            return super(PadRuntime, self).mode_tick()

        # ------------------------------------------------------------ lamps, coils, balls (PAD-1424)
        def pad_running_switch(self, m, name):
            if m.get("mb_on") and name in m["mb_on"] and not m.get("mb_served"):
                self.pad_multiball(m)
            if m.get("add_ball") and name in m["add_ball"]:
                if m["added"] < m["add_times"]:
                    m["added"] += 1
                    log("%s: add a ball on %s (%d of %d)" % (m["name"], name, m["added"], m["add_times"]))
                    self.pad_add_balls(m, 1)
                    self.pad_ball_save(m, max(2, m["mb_save"] if m.get("mb_balls") else 2),
                                       balls=max(2, _balls_in_play(self.game) + 1))
            if isinstance(m.get("hold_on"), list) and name in m["hold_on"]:
                self.pad_hold(m)

        def pad_lamps(self, m, on):
            """Our colour on the mode's lamps, above the game's own (its LED controller at our
            priority), blinking lamp_blink times a second; handed back when it ends. PAD-2493: the scoring shots'
            lamps are a second group with a colour and pattern of its own, and a lamp in both is the shots'."""
            m["lamps_on"] = []
            shots = m.get("shot_lamps") or []
            taken = set(_norm(n) for n in shots)
            self.pad_lamp_group(m, on, [n for n in m.get("lamps") or [] if _norm(n) not in taken], m["lamp_color"],
                                m["lamp_blink"], m.get("lamp_pattern"))
            self.pad_lamp_group(m, on, shots, m.get("shot_lamp_color"), 4, m.get("shot_lamp_pattern"))

        def pad_lamp_group(self, m, on, names, color, blink, pattern):
            if not names:
                return
            g = self.game
            ctl = led_controller(g)
            done = []
            for n in names:
                try:
                    led = _item(getattr(g, "leds", None), n)
                    lamp = None if led is not None else _item(getattr(g, "lamps", None), n)
                    if led is not None and ctl is not None:
                        pat = pattern or ("blink" if blink > 0 else "solid")
                        if on and pat in ("pulse", "chase"):
                            c, rate = color, blink or 4
                            if pat == "pulse":     # PAD-1508: the colour rising and falling
                                half = int(500 / rate)
                                script = [{"color": c, "time": half, "fade": True},
                                          {"color": "000000", "time": half, "fade": True}]
                            else:                  # chase: one lamp at a time, in the lamps line's order
                                step, at = int(1000 / rate), names.index(n)
                                script = [{"color": c if i == at else "000000", "time": step, "fade": False}
                                          for i in range(len(names))]
                            ctl.run_script(led.name, script, priority=PRIORITY, repeat=True, blend=False)
                        elif on:
                            c, b = color, (0 if pat == "solid" else blink or 4)
                            if b > 0:
                                half = int(500 / b)
                                ctl.run_script(led.name, [{"color": c, "time": half, "fade": False},
                                                          {"color": "000000", "time": half, "fade": False}],
                                               priority=PRIORITY, repeat=True, blend=False)
                            else:
                                ctl.enable(led.name, priority=PRIORITY, color=c)
                        else:
                            try:
                                ctl.stop_script(led.name, priority=PRIORITY)
                            except Exception:
                                pass
                            ctl.disable(led.name, priority=PRIORITY)
                        done.append(led.name)
                    elif lamp is not None:
                        pat = pattern or ("blink" if blink > 0 else "solid")
                        if on and pat == "chase" and len(names) > 1:      # PAD-1508: a slot of 32 each
                            at, k = names.index(n), len(names)
                            bits = sum(1 << b for b in range(32) if b * k // 32 == at)
                            lamp.schedule(schedule=bits, cycle_seconds=0, now=True)
                        elif on and pat != "solid" and blink > 0:
                            lamp.schedule(schedule=0x0f0f0f0f if blink >= 4 else 0x00ff00ff,
                                          cycle_seconds=0, now=True)
                        elif on:
                            lamp.enable()
                        else:
                            lamp.disable()
                        done.append(lamp.name)
                    else:
                        log("%s: lamp %s is not one of this game's lamps" % (m["name"], n))
                except Exception:
                    log("%s: lamp %s failed: %s" % (m["name"], n, traceback.format_exc()))
            if not on and done and hasattr(g, "update_lamps"):
                try:
                    g.update_lamps()          # Alice Cooper lights at priority 0, which disable() skips
                except Exception:
                    pass
            if done:
                log("%s: lamps %s %s%s" % (m["name"], " ".join(done), "lit #" + color if on else "handed back",
                                          (", %s" % pattern) if on and pattern else
                                          (", %d flashes a second" % blink) if on and blink else ""))
            if on:
                m["lamps_on"] = m["lamps_on"] + done

        def pad_lamps_tick(self, m, now):
            return None                   # the game's controller keeps ours: nothing to re-assert

        def _pad_coil_item(self, name):
            return _item(getattr(self.game, "coils", None), name)

        def pad_coil(self, m, key):
            spec = m.get(key)
            if not spec:
                return
            name, ms = spec
            c = self._pad_coil_item(name)
            if c is None:
                log("%s: %s %s is not one of this game's coils" % (m["name"], key, name))
                return
            try:
                own = int(getattr(c, "default_pulse_time", 0) or 0)
                use = min(ms, own) if ms and own else (ms or None)
                self.mix.ours(True)
                if use:
                    c.pulse(use)
                else:
                    c.pulse()
                log("%s: %s pulsed %s (%s ms)" % (m["name"], key, c.name, use or own or "its own"))
            except Exception:
                log("%s: %s %s failed: %s" % (m["name"], key, name, traceback.format_exc()))
            finally:
                self.mix.ours(False)

        def pad_hold(self, m):
            spec = m.get("coil_hold")
            if not spec:
                return
            if not m.get("holds_ok"):
                log("%s: coil_hold %s refused: title.cfg has no coil_holds = on" % (m["name"], spec[0]))
                return
            name, ms, power = spec
            c = self._pad_coil_item(name)
            if c is None:
                log("%s: coil_hold %s is not one of this game's coils" % (m["name"], name))
                return
            try:
                self.mix.ours(True)
                c.patter(on_time=power, off_time=32 - power, original_on_time=0, now=True)
                m["held"] = (c, time.time() + ms / 1000.0)
                log("%s: holding %s for %d ms at %d of 32" % (m["name"], c.name, ms, power))
            except Exception:
                log("%s: coil_hold %s failed: %s" % (m["name"], name, traceback.format_exc()))
            finally:
                self.mix.ours(False)

        def pad_unhold(self, m):
            held = m.get("held")
            if not held:
                return
            m["held"] = None
            try:
                held[0].disable()
                log("%s: let go of %s" % (m["name"], held[0].name))
            except Exception:
                log("%s: releasing %s failed: %s" % (m["name"], getattr(held[0], "name", "?"), traceback.format_exc()))

        def pad_add_balls(self, m, n):
            """n more balls into play through the game's own trough (counted as in play)."""
            t = getattr(self.game, "trough", None)
            try:
                um = getattr(self.game, "utilities_mode", None)
                if _timed_trough(t):     # PAD-2375: ApiLib's TroughController
                    if m.get("no_launch"):          # one at a time: the lane holds one (pad_feed_tick serves the rest)
                        self.feed = [n - 1, time.time()]
                        got = t.serve(set_baseline=False)
                        how = "trough.serve, for the plunger"
                    else:                           # its first is the ball already in the lane, when there is one
                        got = t.autolaunch(count=n + (1 if t.balls_on_shooter > 0 else 0))
                        how = "trough.autolaunch"
                elif m.get("no_launch") and hasattr(t, "launch_balls"):    # PAD-2367: auto_launch = no
                    got = t.launch_balls(n, None, stealth=False)
                    how = "trough.launch_balls, for the plunger"
                elif hasattr(t, "add_balls"):
                    got = t.add_balls(n)
                    how = "trough.add_balls"
                elif um is not None and hasattr(um, "launchBallIntoPlay"):
                    # Alice Cooper: its own add-a-ball (counted in play; its trough has no autoplunge coil)
                    got = um.launchBallIntoPlay(count=n, stealth=False)
                    how = "utilities_mode.launchBallIntoPlay"
                elif hasattr(t, "launch_and_autoplunge_balls") and getattr(t, "plunge_coilname", None):
                    got = t.launch_and_autoplunge_balls(n)
                    how = "trough.launch_and_autoplunge_balls"
                else:
                    got = t.launch_balls(n, None, stealth=False)
                    how = "trough.launch_balls"
                log("%s: %d ball(s) asked of the game (%s -> %r), %d in play" % (m["name"], n, how, got,
                                                                                 _balls_in_play(self.game)))
            except Exception:
                log("%s: adding a ball failed: %s" % (m["name"], traceback.format_exc()))

        def pad_feed_tick(self, now):
            """The next of the balls that wait for the plunger, once the lane has been empty for 2 s (PAD-2375)."""
            t = self.game.trough
            if t.balls_on_shooter > 0:
                self.feed[1] = now
            elif now - self.feed[1] >= 2:
                self.feed = [self.feed[0] - 1, now]
                t.serve(set_baseline=False)
                log("multiball: the next ball served for the plunger, %d more" % self.feed[0])

        def pad_multiball(self, m):
            want = m.get("mb_balls") or 0
            have = max(1, _balls_in_play(self.game))
            m["mb_served"], m["mb_seen"], m["mb_at"] = True, False, time.time()
            if want > have:
                self.pad_add_balls(m, want - have)
            log("%s: multiball, %d balls in play wanted, ball save %d s" % (m["name"], want, m["mb_save"]))
            if m["mb_save"]:
                self.pad_ball_save(m, m["mb_save"], balls=max(2, want))

        def pad_balls_tick(self, m, now):
            """A multiball of ours ends the mode once one ball is left for 2 s, after its ball
            save and 3 s more."""
            if not m.get("mb_served"):
                return
            if self.feed[0] > 0:
                self.pad_feed_tick(now)
            if not m.get("mb_seen"):
                if _balls_in_play(self.game) > 1:
                    m["mb_seen"], m["mb_at"] = True, now
                    log("%s: the balls are in play" % m["name"])
                elif now - m["mb_at"] > 20 and m.get("mb_last"):       # PAD-2367
                    if not m.get("mb_told"):
                        m["mb_told"] = True
                        log("%s: FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)"
                            % m["name"])
                elif now - m["mb_at"] > 20:
                    self.pad_stop(m, "the multiball's balls never came")
                return
            if now - m["mb_at"] < m["mb_save"] + 3:
                return
            if _balls_in_play(self.game) <= 1:
                if not m["one_since"]:
                    m["one_since"] = now
                elif now - m["one_since"] >= 2 and m.get("mb_last"):   # PAD-2367
                    if not m.get("mb_told"):
                        m["mb_told"] = True
                        log("%s: one ball left: it plays on to the last ball (multiball_until = last_ball)" % m["name"])
                elif now - m["one_since"] >= 2:
                    self.pad_stop(m, "one ball left")
            else:
                m["one_since"] = 0.0

        def pad_ball_save(self, m, secs, balls=1):
            g = self.game
            secs = save_most(g, secs)                 # PAD-2743
            try:
                if _timed_trough(getattr(g, "trough", None)):             # PAD-2375: it saves every ball
                    g.trough.enable_ball_save(time=secs)
                elif hasattr(g, "enable_ball_saver"):
                    g.enable_ball_saver(num_balls_to_save=balls, time=secs, now=True, allow_multiple_saves=balls > 1)
                else:
                    g.ball_save.start(balls, secs, True, balls > 1)
                log("%s: ball save %d s (%d ball(s))" % (m["name"], secs, balls))
            except Exception:
                log("%s: ball save failed: %s" % (m["name"], traceback.format_exc()))

        def pad_ball_save_off(self, m):
            bs = getattr(self.game, "ball_save", None)
            t = getattr(self.game, "trough", None)
            try:
                if _timed_trough(t):                                       # PAD-2375
                    if 0 < t.ball_save_time_remaining <= m["ball_save"] + 2:
                        t.enable_ball_save(time=0)
                        log("%s: its ball save ended with it" % m["name"])
                    return
                left = bs.time_remaining() if hasattr(bs, "time_remaining") else None
                if bs is not None and bs.is_active() and (left is None or left <= m["ball_save"] + 2):
                    bs.disable()
                    log("%s: its ball save ended with it" % m["name"])
            except Exception:
                pass

        # ------------------------------------------------------------ sounds
        def pad_sound(self, m, key, name=None):
            name = ((m.get("by_now") or {}).get(key) or m["cfg"].get(key, "")) if name is None else name
            if not name:
                return
            if is_file(name):
                self.pad_sound_file(m, key, name)
                return
            try:
                snd = _sound(self.game)
                entry = snd.sounds.get(name)
                if entry is None:
                    log("%s: %s %s: no such sound in this game" % (m["name"], key, name))
                    return
                self.mix.mark(name)                    # PAD-2367: heard whatever game_sounds says
                if self.pad_own_voice(m, key, name, self.mix.kind_of(name, entry) == "speech"):
                    return
                if getattr(snd, "pad_apiav", False) or not (isinstance(entry, dict) and hasattr(snd, "play_voice")):   # PAD-2155: AP's procgame:
                    snd.play(name)                     # play() routes a voice to its own channel itself
                    log("%s: %s %s played (game.sound.play, %s)" % (m["name"], key, name,
                                                                 "a voice" if _is_voice(snd, entry) else "an effect"))
                    return
                if entry.get("is_voice"):
                    busy = _voice_busy()
                    snd.play_voice(name)
                    log("%s: %s %s to the game's voice channel%s" % (m["name"], key, name,
                                                                   ", queued" if busy else ""))
                    self.voices.append([name, list(entry.get("sound_list") or ()), time.time()])
                else:
                    snd.play(name)
                    log("%s: %s %s played as a sound effect (game.sound.play)" % (m["name"], key, name))
            except Exception:
                log("%s: %s %s failed: %s" % (m["name"], key, name, traceback.format_exc()))

        # ------------------------------------------------------------ a mode's own files (PAD-1424)
        def _pad_register(self, m, name, music=False):
            """The file registered with the game's own sound controller once, under a key of ours."""
            snd = _sound(self.game)
            key = "pad_%s_%s" % ("music" if music else "sound", name)
            known = getattr(snd, "music" if music else "sounds", {}) or {}
            if key not in known:
                path = os.path.join(m["dir"], name)
                if music:
                    snd.register_music(key, path)
                else:
                    snd.register_sound(key, path, is_voice=m["sound_channel"] == "speech")
            return key

        def pad_own_voice(self, m, key, name, voice):
            """game_sounds without speech (PAD-2367): the mode's own callout does not wait behind a silent one."""
            if not voice or not self.mix.own_voice(name):
                return False
            log("%s: %s %s on a channel of its own: the game's callouts are off" % (m["name"], key, name))
            return True

        def pad_sound_file(self, m, key, name):
            try:
                k = self._pad_register(m, name)
                self.mix.mark(k)
                if self.pad_own_voice(m, key, k, m["sound_channel"] == "speech"):
                    return
                if m["sound_channel"] == "speech":
                    _sound(self.game).play_voice(k)
                    how = "the game's voice channel"
                else:
                    _sound(self.game).play(k)
                    how = "a sound effect"
                log("%s: %s %s (a file of the mode's own) played as %s" % (m["name"], key, name, how))
            except Exception:
                log("%s: %s %s failed: %s" % (m["name"], key, name, traceback.format_exc()))

        def pad_music(self, m, on):
            name = m.get("music")
            if not name:
                return
            snd = _sound(self.game)
            try:
                if on:
                    k = self._pad_register(m, name, music=True)
                    snd.play_music(k, loops=-1)
                    m["music_on"] = True
                    log("%s: music %s playing (the game's music channel, looped)" % (m["name"], name))
                    return
                if not m.get("music_on"):
                    return
                m["music_on"] = False
                got = snd.stop_music()
                back = "stopped"
                base = getattr(self.game, "base", None)
                if getattr(snd, "pad_apiav", False):
                    back = "stopped, the game's %s back" % got if got else back
                elif base is not None and getattr(base, "music_track", None) and hasattr(base, "start_track"):
                    base.start_track(base.music_track, loops=-1)
                    back = "the game's %s back" % base.music_track
                elif base is not None and hasattr(base, "update_music"):
                    base.update_music()
                    back = "the game's own back (base.update_music)"
                elif hasattr(self.game, "playMainMusic"):
                    self.game.playMainMusic()
                    back = "the game's main music back"
                log("%s: music %s %s" % (m["name"], name, back))
            except Exception:
                log("%s: music %s failed: %s" % (m["name"], name, traceback.format_exc()))

        def pad_media(self, m, on):
            """The picture and video of the mode's own, under its panel on its layer."""
            if not on:
                if m.get("media_layers"):
                    log("%s: picture/video taken off the screen" % m["name"])
                m["media_layers"] = None
                return
            if not (m.get("picture") or m.get("video")) or unity_client(self.game) is not None:
                return
            out = []
            sw = _display_size(self.game)[0]
            sh = _display_size(self.game)[1]
            try:
                dmd = AV.dmd_of(self.game)
            except Exception:
                log("%s: no procgame.dmd: no picture or video" % m["name"])
                return
            free = MX.hud_free(self.pad_title.get("hud_at")) if m.get("hud") else None     # PAD-2367
            box = lambda at: MX.hud_box(at, free) if free else at
            if free:
                log("%s: the game's score stays in view (hud): the screen's %d %d %d %d is the mode's" % ((m["name"],) + free))
            if m.get("video"):
                try:
                    out.append(self._pad_movie(dmd, os.path.join(m["dir"], m["video"]), m["video_loop"], box(m["video_at"])))
                    log("%s: video %s on the screen at %s%s" % (m["name"], m["video"], m["video_at"],
                                                              ", looped" if m["video_loop"] else ", once"))
                except Exception:
                    log("%s: video %s failed: %s" % (m["name"], m["video"], traceback.format_exc()))
            if m.get("picture"):
                try:
                    a = dmd.Animation().load(os.path.join(m["dir"], m["picture"]))
                    f = a.frames[0]
                    lay = dmd.FrameLayer(opaque=False, frame=f)
                    out.append(self._pad_place(dmd, lay, box(m["picture_at"]), sw, sh, f.width, f.height, frame=f))
                    log("%s: picture %s (%dx%d) on the screen at %s" % (m["name"], m["picture"], f.width, f.height,
                                                                     m["picture_at"]))
                except Exception:
                    log("%s: picture %s failed: %s" % (m["name"], m["picture"], traceback.format_exc()))
            m["media_layers"] = out or None

        def _pad_movie(self, dmd, path, loop, at):
            v = PV.movie(dmd, path, repeat=loop, log=log)
            sw, sh = _display_size(self.game)[0], _display_size(self.game)[1]
            return self._pad_place(dmd, v, at, sw, sh, v.get_width(), v.get_height())

        # PAD-2492: the clip a mode plays once it has ended, until it is over, END_CLIP_MAX, or another of ours starts
        def pad_end_clip(self, m):
            if not m.get("video_end") or unity_client(self.game) is not None:
                return
            self.pad_end_clip_off("another one starts")
            path = os.path.join(m["dir"], m["video_end"])
            try:
                dmd = AV.dmd_of(self.game)
                free = MX.hud_free(self.pad_title.get("hud_at")) if m.get("hud") else None
                layer = self._pad_movie(dmd, path, False, MX.hud_box(m["video_end_at"], free) if free else m["video_end_at"])
                secs = getattr(dmd, "movie_secs", lambda p: AV.movie_facts(p)[2])(path)
            except Exception:
                log("%s: video_end %s failed: %s" % (m["name"], m["video_end"], traceback.format_exc()))
                return
            secs = min(secs, END_CLIP_MAX) if secs > 0 else END_CLIP_MAX
            self.end_clip = (m, layer, time.time() + secs)
            log("%s: video %s on the screen after its end, %.1f s" % (m["name"], m["video_end"], secs))

        def pad_end_clip_off(self, why):
            if self.end_clip is None:
                return
            log("%s: the clip after its end is off the screen (%s)" % (self.end_clip[0]["name"], why))
            self.end_clip = None

        def _pad_place(self, dmd, layer, at, sw, sh, w, h, frame=None):
            """Fitted in the box (x y w h, percent of the screen), its shape kept, centred."""
            bx, by, bw, bh = at[0] * sw // 100, at[1] * sh // 100, at[2] * sw // 100, at[3] * sh // 100
            w, h = max(1, int(w or bw)), max(1, int(h or bh))
            k = min(float(bw) / w, float(bh) / h)
            nw, nh = max(1, int(w * k)), max(1, int(h * k))
            if frame is not None:
                if (nw, nh) != (w, h):
                    frame.scale(None, nw, nh)
            else:
                layer = _fit_layer(dmd, layer, nw, nh)     # a video: always, its frames may not be the size they say
            layer.set_target_position(bx + (bw - nw) // 2, by + (bh - nh) // 2)
            return layer

        def pad_watch_voices(self):
            playing = _voice_now()
            while self.voices:
                key, sounds, at = self.voices[0]
                if playing is not None and any(playing is s for s in sounds):
                    log("callout %s played on the game's voice channel" % key)
                elif time.time() - at > 30:
                    log("callout %s never played: the game dropped its voice queue" % key)
                else:
                    return
                self.voices.pop(0)

        # ------------------------------------------------------------ the panel
        def pad_draw(self, timer_only=False):
            if self.pad_video is not None:          # PAD-1675: the video mode's layer is the screen
                self.pad_show_play(self.pad_video)
                return
            try:
                tcp = unity_client(self.game)
                if tcp is not None and self.pad_menu_text(tcp):      # PAD-2369
                    return
                AV.drawing(self, True)
                if self.over_layer is not None and self.layer is self.over_layer:
                    self.layer = self.over_base
                self._pad_draw(timer_only)
                if tcp is None:
                    self.pad_over_draw()
            except Exception:
                log("panel failed: %s" % traceback.format_exc())
                self.layer = None
            finally:
                AV.drawing(self, False)

        def pad_menu_text(self, tcp):
            """PAD-2369: a menu on a screen that takes text only (Alice Cooper): its title, then its choices."""
            menu = self.blocks.menu_view()
            if menu is None:
                if self.over_key is not None:
                    self.over_key = self.panel_key = None
                return False
            now = time.time()
            if menu != self.over_key or now - self.unity_sent >= UNITY_REFRESH:
                self.over_key = menu
                title, items, rgb, secs = menu
                lines = {0: ("%s   %d" % (title, secs), 0xffffff)}
                for i, (text, on) in enumerate(items):
                    lines[i + 1] = ("> %s <" % text if on else text, rgb if on else 0x909090)
                unity_panel(tcp, {"cfg": {}, "title": "", "total": 0}, -1, (False, None, lines))
                self.unity_sent = now
            return True

        def _pad_draw(self, timer_only):
            m = self.shown
            nm = getattr(_state.get("feed"), "names", None)
            if nm is not None and nm.banner:                # PAD-2467: over any panel, for its seconds
                p, name = nm.banner
                tcp, now = unity_client(self.game), time.time()
                if self.panel_key == ("name", p, name) and (tcp is None or now - self.unity_sent < UNITY_REFRESH):
                    return
                self.panel_key = ("name", p, name)
                fake = {"cfg": NAME_PANEL, "title": "PLAYER %d" % p, "total": name}
                if tcp is not None:
                    unity_panel(tcp, fake, -1)
                    self.unity_sent = now
                else:
                    self.layer = panel_layer(self.game, fake, -1)
                return
            if self.panel_key is not None and self.panel_key[0] == "name":
                self.panel_key = None
            if self.co_banner_until and (m is None or not m["running"]):
                if time.time() < self.co_banner_until:      # PAD-2137: the sides' scores at a ball's start
                    if self.panel_key != ("coop",):
                        self.panel_key = ("coop",)
                        t, v = coop_banner(COOP["game"], self.co_sc[:self.co_n])
                        fake = {"cfg": {"panel": "top"}, "title": t, "total": v}
                        tcp = unity_client(self.game)
                        if tcp is not None:
                            unity_panel(tcp, fake, -1)
                            self.unity_sent = time.time()
                        else:
                            self.layer = panel_layer(self.game, fake, -1)
                    return
                self.co_banner_until, self.panel_key = 0.0, None
            if self.end_clip is not None and (m is None or not m["running"]):     # PAD-2492
                if self.panel_key != ("end", self.end_clip[0]["file"]):
                    self.panel_key = ("end", self.end_clip[0]["file"])
                    self.layer = AV.dmd_of(self.game).GroupedLayer(_display_size(self.game)[0], _display_size(self.game)[1],
                                                                   [self.end_clip[1]], opaque=False)
                return
            board = self.pad_board_up()                     # PAD-2367
            if board is not None:
                key = ("board", board["file"], tuple(sorted(board["all_got"].get(self.pad_side_key(), ()))))
                if self.panel_key != key:
                    self.panel_key = key
                    self.layer = self.pad_board_layer(board)
                return
            if m is not None and m["running"] and m["cfg"].get("panel", "middle") == "none" and m.get("media_layers") \
                    and unity_client(self.game) is None:
                if self.panel_key != ("media", m["file"]):
                    self.panel_key = ("media", m["file"])
                    self.layer = self.pad_compose(m, None)
                return
            if m is None or not m["running"] or m["cfg"].get("panel", "middle") == "none":
                self.layer, self.panel_key = None, None
                tcp = unity_client(self.game)
                if tcp is not None and self.unity_sent:
                    unity_clear(tcp)
                    # PAD-2580: the player takes a text down at the end of its frame, so one replaced and cleared within a
                    # frame leaves its newer copy up.  Cleared again a little later.
                    self.unity_sent, self.unity_again = 0.0, time.time() + 0.3
                return
            secs = int(max(0.0, m["left"]) + 0.999) if m["seconds"] > 0 else -1
            scr = self.blocks.screen(m)
            key = (m["file"], m["title"], m["total"], secs, scr[0], scr[1], sorted(scr[2].items()))
            tcp = unity_client(self.game)
            if tcp is not None:
                now = time.time()
                if key == self.panel_key and now - self.unity_sent < UNITY_REFRESH:
                    return
                self.panel_key, self.unity_sent = key, now
                if m.get("blocks") is None:
                    unity_panel(tcp, m, secs)
                else:
                    unity_panel(tcp, m, secs, scr)
                return
            if key == self.panel_key:
                return
            self.panel_key = key
            self.layer = self.pad_compose(m, panel_layer(self.game, m, secs) if m.get("blocks") is None else
                                          panel_layer(self.game, m, secs, scr))

        def pad_compose(self, m, panel):
            media = m.get("media_layers") or []
            if not media:
                return panel
            dmd = AV.dmd_of(self.game)
            return dmd.GroupedLayer(_display_size(self.game)[0], _display_size(self.game)[1],
                                    media + ([panel] if panel is not None else []), opaque=False)

        # ------------------------------------------------------------ the port report
        def write_port(self, scored=None):
            try:
                p = port_report(self.game)
                if scored is not None:
                    p["points_scale_measured"] = {"asked": 1000, "scored": scored,
                                                  "multiplier": getattr(self.game, "multiplier", 1)}
                with open(self.port_path, "w") as f:
                    json.dump(p, f, indent=1, sort_keys=True)
                log("port report written to %s: %d switches, %d lamps, %d sounds (%d voice), %d game "
                    "modes, %d fonts" % (self.port_path, len(p["switches"]), len(p["lamps"]), len(p["sounds"]),
                                         p["voice_lines"], len(p["game_modes"]), len(p["fonts"])))
            except Exception:
                log("port report failed: %s" % traceback.format_exc())

    return PadRuntime


# ============================================================================ the input trace (PAD-1806)
# Every switch edge of each game (the P-ROC's own switch numbers, the ones the rig's control socket
# takes), the switches closed as it starts, each ball's end with the scores, the game's end, and this
# runtime's own lines - in the lines Stern's runtime and the Godot one write (MODE_SDK.md "The input
# trace"), so the Emulate tab's Replay a machine game plays it on the rig. Written to
# /game/logs/pad_input_trace at each ball's end, the game's end and every 2 s between; past 2 MB it
# moves to .1 at the next game's start. At the game's end, with a USB stick in (/game/media, where
# the game itself copies its error log), the trace, the mode log and the settings as the game found
# them (its config/game_user_*.yaml, copied aside as it starts) go on the stick in pad_logs/. pad/modes/no_input_trace turns it
# off. Nothing here may raise into the game: every step is guarded.
TRACE_MAX = 2 * 1024 * 1024
TRACE_LEAD_MS = 15000
TRACE_FLUSH_MS = 2000
TRACE_STICK = "/game/media"
_T0 = time.time()


def _ms():
    return int((time.time() - _T0) * 1000)


class Beat(object):
    """On a replay's clock (PAD_SPEED, tools/replay/replayclock.py): how far apart the passes of the game's loop are, in
    ms of its own time, for the feeder to slow a game that can't keep up. A long gap counts by its length: what a
    switch change would wait. Never on a machine."""

    def __init__(self, path):
        self.path, self.at, self.sum, self.sq = path, None, 0, 0

    def tick(self, ms):
        gap = ms - self.at if self.at is not None else 0
        self.at = ms
        if gap <= 0:
            return
        self.sum += gap
        self.sq += gap * gap
        if self.sum >= 500:
            try:
                with open(self.path, "r+b") as f:
                    f.seek(16)
                    f.write(struct.pack("<I", int(self.sq // self.sum)))
            except (OSError, IOError):
                pass
            self.sum = self.sq = 0


class Trace(object):
    seed_file = None          # replay_seed in the mode folder (make_trace)
    maker = "spooky"          # whose game it is, in the start line (PAD-2376): title.cfg's trace_maker
    settings_from = None      # a folder that holds all the game's settings (American Pinball's local_config)

    def __init__(self, path, key, version, runtime="proc", log_path=None, settings_at=None, stick=TRACE_STICK,
                 game_dir=None):
        self.path, self.key, self.version, self.runtime = path, key, version, runtime
        self.log_path = log_path
        self.settings_at = settings_at or os.path.join(os.path.dirname(path), "pad_game_settings")
        self.stick = stick
        self.game_dir = game_dir or os.path.dirname(_HERE)
        self.state = {}         # switch number: closed, as the board last said
        self.lead = []          # [(ms, line)]: edges outside a game, the last TRACE_LEAD_MS
        self.buf = []
        self.in_game = False
        self.game = 0
        self.balls = 0
        self.scores = [0, 0, 0, 0]
        self.flushed_at = 0
        self.cost = 0.0         # seconds of writing
        self.say_scores = os.environ.get("PAD_TRACE_SCORES") == "1"     # PAD-2469: for a video of a replay
        self.beat = Beat(os.environ["PAD_SPEED"]) if os.environ.get("PAD_SPEED") else None

    def board_edge(self, sw, closed):
        """A switch the board reports: noted when its contacts changed (a switch may report twice)."""
        if sw is None or self.state.get(sw) == closed:
            return
        self.state[sw] = closed
        self.edge(sw, closed)

    def edge(self, sw, on):
        ms = _ms()
        line = "[sw] %d ms %s%dh" % (ms, "+" if on else "-", int(sw))
        if self.in_game:
            self.buf.append(line)
            if len(self.buf) >= 6000:
                self.flush()
            return
        self.lead.append((ms, line))
        while self.lead and ms - self.lead[0][0] > TRACE_LEAD_MS:
            self.lead.pop(0)

    def mode_line(self, msg):
        if self.in_game:
            self.buf.append("[mode] %d ms %s" % (_ms(), msg))
            if msg.startswith("game event "):
                self.flush()           # at once: a replay waits for the game's own events (spkreplay.py)

    def tick(self):
        """Every so often: a machine switched off mid-ball keeps all but the last 2 s."""
        if self.beat:
            self.beat.tick(_ms())
        if self.in_game and self.buf and _ms() - self.flushed_at >= TRACE_FLUSH_MS:
            self.flush()

    def game_start(self, closed):
        if self.in_game:
            self.game_over(self.scores, cut=True)
        t0 = time.time()
        try:
            if os.path.getsize(self.path) > TRACE_MAX:
                os.rename(self.path, self.path + ".1")
        except OSError:
            pass
        self.cost = time.time() - t0
        ms = _ms()
        self.game += 1
        self.balls = 0
        self.scores = [0, 0, 0, 0]
        self.in_game = True
        self.buf = [l for _, l in self.lead]
        self.lead = []
        self.buf.append("[trace] %d ms game %d start at %d - %s %s, switches 0..255, %s %s" % (
            ms, self.game, int(time.time()), self.key, self.version, self.maker, self.runtime))
        self.buf.append("[swstate] %d ms closed %s" % (ms, ",".join(str(n) for n in sorted(closed))))
        self.buf.append("[rand] %d ms seed %d" % (ms, self.seed_random()))
        self.flushed_at = ms
        self.snapshot()

    def seed_random(self):
        """Python's random, seeded at each game's start and the number noted: a replay seeds its game with
        the record's (replay_seed in the mode folder, machine_replay writes it), so the game's random awards
        come out as they did on the machine (Alice Cooper's spinner values are drawn by randint)."""
        import random
        seed = None
        if self.seed_file and os.path.exists(self.seed_file):
            try:
                with open(self.seed_file) as f:
                    seed = int(f.read().split()[0])
                log("input trace: the game's random seeded with the record's %d (%s)" % (seed, self.seed_file))
            except (OSError, IOError, ValueError, IndexError):
                seed = None
        if seed is None:
            seed = random.SystemRandom().randrange(1 << 31)
        random.seed(seed)
        return seed

    def snapshot(self):
        """The settings as this game found them, for its replay (the game's end changes its audits): the
        game's own config/game_user_*.yaml, kept under game/<the game's folder>/config/, or the whole of
        settings_from under its own name."""
        import subprocess
        root, folder = os.path.split(self.game_dir)
        sh = ("rm -rf '%s'; mkdir -p '%s/game' || exit 0; cd '%s' || exit 0; "
              "for f in '%s'/config/game_user_*; do [ -f \"$f\" ] || continue; "
              "mkdir -p \"%s/game/$(dirname \"$f\")\" && cp -f \"$f\" \"%s/game/$f\"; done; true"
              % (self.settings_at, self.settings_at, root, folder, self.settings_at, self.settings_at))
        if self.settings_from:
            sh = "rm -rf '%s'; mkdir -p '%s' && cp -r '%s' '%s/'; true" % (
                self.settings_at, self.settings_at, self.settings_from, self.settings_at)
        try:
            subprocess.Popen(["/bin/sh", "-c", sh])
        except Exception:
            log("input trace: the settings could not be copied aside: %s" % traceback.format_exc())

    def score_now(self, scores):
        """Every change of the score, for a video of a replay (PAD-2469)."""
        now = (list(scores) + [0, 0, 0, 0])[:4]
        for n in range(len(scores[:4])):
            if now[n] != self.scores[n]:
                self.buf.append("[score] %d ms player %d %d" % (_ms(), n + 1, now[n]))
        if scores:              # the game empties its players at its end
            self.scores = now

    def ball_end(self, player, scores):
        if not self.in_game:
            return
        self.scores = (list(scores) + [0, 0, 0, 0])[:4]
        self.balls += 1
        self.buf.append("[trace] %d ms ball_end %d player %d scores %d %d %d %d" % tuple(
            [_ms(), self.balls, player] + self.scores))
        self.flush()

    def game_over(self, scores, cut=False):
        if not self.in_game:
            return
        self.scores = (list(scores) + [0, 0, 0, 0])[:4]
        self.buf.append("[trace] %d ms game %d over%s scores %d %d %d %d" % tuple(
            [_ms(), self.game, " (cut short)" if cut else ""] + self.scores))
        self.flush()
        self.in_game = False
        log("input trace: game %d written, %d ms of writing" % (self.game, int(self.cost * 1000)))
        self.to_stick()

    def flush(self):
        if not self.buf:
            return
        t0 = time.time()
        try:
            with open(self.path, "a") as f:
                f.write("\n".join(self.buf) + "\n")
        except (IOError, OSError) as e:
            log("input trace: cannot write %s: %s" % (self.path, e))
        self.buf = []
        self.flushed_at = _ms()
        self.cost += time.time() - t0

    def to_stick(self):
        """In the background (a stick is slow); only when a stick is mounted there, never onto the disk below."""
        import subprocess
        dest = os.path.join(self.stick, "pad_logs")
        sh = ("grep -q ' %s ' /proc/mounts || exit 0; D='%s'; mkdir -p \"$D\" || exit 0; "
              "cp -f '%s' \"$D/\" 2>/dev/null; cp -f '%s.1' \"$D/\" 2>/dev/null; cp -f '%s' \"$D/pad_modes.log\" 2>/dev/null; "
              "rm -rf \"$D/settings\"; [ -d '%s' ] && cp -rf '%s' \"$D/settings\"; "
              "printf 'title %%s\\nversion %%s\\nruntime %%s\\nmaker %%s\\n' '%s' '%s' '%s' '%s' > \"$D/info.txt\"; sync") % (
            self.stick, dest, self.path, self.path, self.log_path or "/nonexistent", self.settings_at,
            self.settings_at, self.key, self.version, self.runtime, self.maker)
        try:
            p = subprocess.Popen(["/bin/sh", "-c", sh])
            log("input trace: to the USB stick (%s), pid %d" % (dest, p.pid))
        except Exception:
            log("input trace: the USB stick copy failed: %s" % traceback.format_exc())


def make_trace(title, mode_dir, maker="spooky", path=None, settings=None):
    """The input trace, on unless the mode folder is off or holds no_input_trace; None when off. The Big Lebowski's
    runtime (padmodes_dp.py) gives its own *path*, and the folder its *settings* are in."""
    if not os.path.isdir(mode_dir) or os.path.exists(os.path.join(mode_dir, "off")):
        return None
    if os.path.exists(os.path.join(mode_dir, "no_input_trace")):
        log("%s/no_input_trace is there: no input trace" % mode_dir)
        return None
    path = os.environ.get("PAD_INPUT_TRACE") or path or "/game/logs/pad_input_trace"
    try:
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
    except OSError as e:
        log("input trace: no folder for %s (%s): no input trace" % (path, e))
        return None
    folder = os.path.basename(os.path.dirname(_HERE))
    key = str(title.get("trace_game") or {"RickAndMorty": "rm", "code": "ac"}.get(folder, folder))
    version = str(title.get("trace_version") or "")
    tr = Trace(path, key, version, "proc", log_path=_state["log"] or _log_paths()[0])
    tr.maker = str(title.get("trace_maker") or maker)
    if tr.maker == "ap":        # every American Pinball title keeps its settings, audits and scores in one folder
        settings = "/game/local_config"
    tr.settings_from = settings
    tr.seed_file = os.path.join(mode_dir, "replay_seed")
    _state["trace"] = tr
    log("input trace: %s (%s %s)" % (path, key, version))
    return tr


# ============================================================================ the score feed (PAD-2101)
# The Network tab's Score feed: pad/modes/scorefeed.cfg (pinball_decryptor/plugins/mode_feed.py) names the owner's
# server; each game's final scores are posted there as Stern's are (PAD-1204), and with ``live`` each thing that
# happens while it is played (PAD-1575).  A thread of its own posts, one at a time (HTTP/1.0): a report gets up to 3
# tries 10 s apart, 5 s each; a live event one try of 1.5 s, and one not taken holds the next ones back 5 s.  The
# game never waits.
FEED_CFG = "scorefeed.cfg"


def _json_str(v):
    return json.dumps(v if v is None else (v if isinstance(v, type(u"")) else str(v).decode("utf-8", "replace")
                                            if sys.version_info[0] < 3 else str(v)))


def http_post(host, port, path, body, wait, sign=None):
    """(status, why): one HTTP/1.0 POST of *body* (*sign*: its X-PAD-Sign, PAD-2293); status 0 when no answer."""
    import socket
    s = None
    try:
        s = socket.create_connection((host, port), wait)
        s.settimeout(wait)
        data = body.encode("utf-8") if not isinstance(body, bytes) else body
        at = host if port == 80 else "%s:%d" % (host, port)
        s.sendall(("POST %s HTTP/1.0\r\nHost: %s\r\nUser-Agent: PAD-score-feed\r\nContent-Type: "
                   "application/json\r\n%sContent-Length: %d\r\nConnection: close\r\n\r\n" % (
                       path, at, "X-PAD-Sign: %s\r\n" % sign if sign else "", len(data))).encode("ascii") + data)
        got = b""
        while b"\r\n" not in got and len(got) < 256:
            c = s.recv(256)
            if not c:
                break
            got += c
        line = got.split(b"\r\n")[0].decode("latin-1")
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("HTTP/") and parts[1].isdigit():
            return int(parts[1]), line
        return 0, "no HTTP answer"
    except Exception as e:                              # noqa: BLE001 - said in the log, never raised
        return 0, str(e) or e.__class__.__name__
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:                           # noqa: BLE001
                pass


def http_ask(host, port, method, path, body, wait, head="", most=1500):
    """(status, why, what a 200 answered - b"" for any other): one HTTP/1.0 request of at most *wait* seconds; an
    answer longer than *most* bytes is none. PAD-2467: the names come in the answer to a live event."""
    import socket
    s, end = None, time.time() + wait
    try:
        s = socket.create_connection((host, port), wait)
        s.sendall(("%s %s HTTP/1.0\r\nHost: %s\r\nUser-Agent: PAD-score-feed\r\n%sConnection: close\r\n%s\r\n" % (
            method, path, host if port == 80 else "%s:%d" % (host, port), head,
            "Content-Type: application/json\r\nContent-Length: %d\r\n" % len(body) if method == "POST" else "")
            ).encode("ascii") + body)
        got, st, line, at, want = b"", 0, "no HTTP answer", -1, None
        while len(got) <= most + 2048:
            s.settimeout(max(0.05, end - time.time()))
            c = s.recv(8192)
            got += c
            if not st and (b"\r\n" in got or not c):
                line = got.split(b"\r\n")[0].decode("latin-1")
                parts = line.split()
                if len(parts) < 2 or not parts[0].startswith("HTTP/") or not parts[1].isdigit():
                    return 0, "no HTTP answer", b""
                st = int(parts[1])
                if st != 200:
                    return st, line, b""
            if at < 0 and b"\r\n\r\n" in got:
                at = got.index(b"\r\n\r\n") + 4
                m = re.search(r"(?im)^content-length:\s*(\d+)\s*$", got[:at].decode("latin-1").replace("\r", ""))
                want = int(m.group(1)) if m else None
            if at >= 0 and want is not None and len(got) - at >= want:
                return st, line, got[at:at + want] if want <= most else b""
            if not c:
                return st, line, got[at:] if at >= 0 and want is None and len(got) - at <= most else b""
            if time.time() > end:
                return (st, line, b"") if st else (0, "timed out", b"")
        return st, line, b""
    except Exception as e:                              # noqa: BLE001 - said in the log, never raised
        return 0, str(e) or e.__class__.__name__, b""
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:                           # noqa: BLE001
                pass


class Names(object):
    """PAD-2467: the players' names, typed on the app's phone page. The answer to a live event carries them
    ({"rev":N,"names":[..],"show":[..],"voice":"/names/voice/N/"}; 204: none are set), and each voice is a WAV fetched
    from the feed's own server at <voice><player>. At each turn the player's name is on the screen for 3.5 s and
    spoken once. As pad_mode_runtime.c (Spike 2 and 3) does it: an extra ball is not a new turn, a game whose start
    the app did not answer has no names, and player 1's turn waits up to 4 s for that answer.

    The feed's thread runs answered() and fetch(); the game's runs the rest, and reads self.got, which is only ever
    replaced whole."""
    on = None                               # the game's one, once the score feed runs (level_of asks it)
    TURN, BANNER, WAIT, AGAIN, MOST_WAV = 4.0, 3.5, 2.0, 5.0, 400000

    def __init__(self, host, port):
        self.host, self.port = host, port
        self.got = None                     # {"rev", "names" (as typed), "show" (plain letters), "voice", "wavs", "levels"}
        self.start_at = 0.0                 # the game_start still to be answered
        self.last = self.turn = 0           # whose turn it was; the turn being announced
        self.turn_at = self.banner_at = self.fetch_at = 0.0
        self.shown = False
        self.banner = None                  # (player, name) while it is on the screen
        Names.on = self
        log("names: shown and spoken when the app has them")

    # -------------------------------------------------------------- the feed's thread
    @staticmethod
    def read(body):
        """The answer as self.got, or None: anything that is not one is no names at all."""
        try:
            d = json.loads(body.decode("utf-8"))
            text = type(u"")
            rev = int(d["rev"])
            if rev <= 0 or not isinstance(d["names"], list):
                return None
            names = [n.strip()[:24] if isinstance(n, text) else u"" for n in d["names"][:4]]
            show = d.get("show")
            show = [n if isinstance(n, text) else u"" for n in show[:4]] if isinstance(show, list) else names
            show = [str(n.strip()[:24].encode("ascii", "ignore").decode("ascii")) for n in show]
            show += [""] * (len(names) - len(show))
            voice = d.get("voice")
            if not isinstance(voice, text) or not re.match(r"/names/voice/[0-9]+/\Z", voice):
                voice = ""                  # a path of the app's own, never another address
            return {"rev": rev, "names": names, "show": show, "voice": str(voice), "wavs": {},
                    "levels": Names.read_levels(d.get("levels"), names)} if any(names) else None
        except Exception:                   # noqa: BLE001 - a server that is not PAD's may answer anything
            return None

    @staticmethod
    def read_levels(v, names):
        """PAD-2690: a whole number for each name, held to -3..3; anything else counts as 0."""
        v = (v if isinstance(v, list) else []) + [0] * 4
        whole = lambda x: isinstance(x, (int, type(2 ** 70))) and not isinstance(x, bool)  # noqa: E731
        return [int(max(-3, min(3, x))) if n and whole(x) else 0 for n, x in zip(names, v)]

    def forget(self, why):
        was, self.got, self.start_at = self.got, None, 0.0
        if was:
            log("names: gone - %s" % why)

    def answered(self, event, st, body):
        if not 200 <= st < 300:
            if event == "game_start":
                self.forget("the app did not answer when the game started")
            return
        new = self.read(body) if st == 200 else None
        old = self.got
        if new is None:
            self.forget("the app has none set")
            return
        if old is None or (old["rev"], old["voice"]) != (new["rev"], new["voice"]):
            if old and old["rev"] == new["rev"]:
                new["wavs"] = old["wavs"]
            self.got, self.fetch_at = new, 0.0
            log("names: %s (revision %d%s)" % (", ".join('"%s"' % n for n in new["show"]), new["rev"],
                                               ", spoken" if new["voice"] else ""))
            for i, h in enumerate(new["levels"]):
                if h and LEVELS["hc_on"]:
                    log("handicap: player %d (%s) at %+d, with the name" % (i + 1, new["show"][i], h))
        if event == "game_start":
            self.start_at = 0.0
        self.fetch()

    def fetch(self):
        got = self.got
        if not got or not got["voice"] or time.time() < self.fetch_at:
            return
        for i, n in enumerate(got["names"]):
            if not n or i + 1 in got["wavs"]:
                continue
            st, why, wav = http_ask(self.host, self.port, "GET", "%s%d" % (got["voice"], i + 1), b"", self.WAIT,
                                    most=self.MOST_WAV)
            if st == 404:
                got["wavs"][i + 1] = None                   # this one has no voice
                continue
            try:
                if st != 200:
                    raise ValueError(why)
                got["wavs"][i + 1], secs = self.keep(wav, i + 1)
                log("names: player %d's voice is here, %d ms" % (i + 1, secs * 1000))
            except Exception as e:                          # noqa: BLE001
                self.fetch_at = time.time() + self.AGAIN
                log("names: player %d's voice did not come - %s" % (i + 1, e))
                return

    @staticmethod
    def keep(wav, player):
        """The voice written out for the game's mixer, 3 s of it at most -> (its file, its seconds)."""
        import struct                       # not the wave module: Dutch Pinball's own Python has none
        import tempfile
        fmt = frames = None
        at = 12 if wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" else len(wav)
        while at + 8 <= len(wav) and frames is None:
            kind, size = wav[at:at + 4], struct.unpack("<I", wav[at + 4:at + 8])[0]
            if kind == b"fmt " and size >= 16:
                fmt = struct.unpack("<HHIIHH", wav[at + 8:at + 24])
            elif kind == b"data":
                frames = wav[at + 8:at + 8 + size]
            at += 8 + size + (size & 1)
        if fmt is None or frames is None or fmt[0] != 1 or fmt[1] != 1 or fmt[5] != 16 or not 8000 <= fmt[2] <= 48000:
            raise ValueError("it is no voice")
        rate = fmt[2]
        frames = frames[:rate * 3 * 2]
        frames = frames[:len(frames) & ~1]
        if not frames:
            raise ValueError("it is empty")
        fd, path = tempfile.mkstemp(".wav", "pad_name%d_" % player)
        with os.fdopen(fd, "wb") as f:
            f.write(struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(frames), b"WAVE", b"fmt ", 16, 1, 1, rate,
                                rate * 2, 2, 16, b"data", len(frames)))
            f.write(frames)
        return path, len(frames) / 2.0 / rate

    # -------------------------------------------------------------- the game's thread
    def level(self, p):
        """PAD-2690: the handicap that came with the name of player index p (0 = player 1); 0 none, and the operator's
        holds. None while the start of this game has no answer: the names here may be the last game's."""
        got = self.got
        return got["levels"][p] if got and LEVELS["hc_on"] and not self.start_at and 0 <= p < len(got["levels"]) else 0

    def waiting(self, now):
        """A level may still come for the game that just started: what is settled once a ball waits for it."""
        return bool(LEVELS["hc_on"] and self.start_at and now - self.start_at <= self.TURN)

    def game_start(self):
        self.last = self.turn = 0
        self.start_at = time.time()

    def ball_start(self, player):
        if player != self.last and 1 <= player <= 4:
            self.last = self.turn = player
            self.turn_at, self.shown = time.time(), False

    def json(self, players):
        ""","names":[..] for the players of this game; "" when none of them has a name."""
        got = self.got
        out = ((got["names"] if got else []) + [u""] * 4)[:max(1, players)]
        return ',"names":[%s]' % ",".join(_json_str(n) for n in out) if any(out) else ""

    def tick(self, now):
        """True when what the screen shows has changed."""
        change = False
        if self.start_at and now - self.start_at > self.TURN:
            self.forget("the app did not answer when the game started")
        if self.turn and now - self.turn_at > self.TURN:
            self.turn = 0
        got = self.got
        if self.turn and not self.start_at:
            p = self.turn
            if not got or p > len(got["names"]) or not got["names"][p - 1]:
                self.turn = 0
            else:
                if not self.shown:
                    self.shown = change = True
                    self.banner, self.banner_at = (p, got["show"][p - 1] or "PLAYER %d" % p), now
                    log("names: player %d's turn, %s" % (p, got["show"][p - 1]))
                if p in got["wavs"] and not ACCESS["q"] and now >= ACCESS["busy_to"]:     # not over a spoken score
                    self.turn = 0
                    if got["wavs"][p]:
                        ACCESS["busy_to"] = now + play_voice(got["wavs"][p], got["wavs"][p])
                        log("names: player %d's name is spoken, %d ms after their turn came" % (
                            p, (now - self.turn_at) * 1000))
        if self.banner and now - self.banner_at >= self.BANNER:
            self.banner, change = None, True
        return change


# ---------------------------------------------------------------------------- champion photos (PAD-2466)
# The app's phone page takes a photo of a player with a new high score, and between games the machine shows it on its
# whole screen.  As pad_mode_runtime.c (Spike 2 and 3) does it, with the same words in the log:
#   GET /champions?game=<title>&scores=table   the ids of this game's photos, newest first, every 15 s of attract
#   GET /champions/<id>/<W>x<H>.jpg            one, the size of the game's screen, a few seconds before it is due
#   POST /scores {"event":"high_score",..}     a new row of the game's own high scores: who, the initials, the score
# An app without the page answers 404: nothing is asked for but the list, nothing shows and nothing is told.
# Every game here keeps its high scores in a table this runtime reads before and after a game, so the phone never has to
# ask for the initials.  The pictures stay in memory.
PH_IDS, PH_MOST, PH_HIGHS = 64, 8 << 20, 4
#: the buttons a player or the operator presses, by the switch's name; not a flipper's end of stroke
PH_BUTTON = re.compile(r"(?i)flip|start|launch|button|btn|action|coin|credit|lock.?bar|^(enter|exit|up|down)$|service|menu|"
                       r"tilt|magna|antigravity")


def ph_escape(title):
    """The title in a web address: its UTF-8 bytes, all but letters, digits and -._~ as %XX."""
    raw = title.encode("utf-8") if isinstance(title, type(u"")) else title
    return "".join(chr(c) if re.match(r"[A-Za-z0-9._~-]", chr(c)) else "%%%02X" % c for c in bytearray(raw))


def ph_read(body):
    """The app's list as (its revision, the ids), or the word for the log on why it is none."""
    if not body:
        return "half an answer"
    lines = body.decode("latin-1").replace("\r", "").split("\n")
    m = re.match(r"PADPHOTOS1 (\d{1,18}) (\d{1,6})\Z", lines[0])
    if not m:
        return "the answer is no list of photos"
    ids = lines[1:1 + int(m.group(2))]
    if len(ids) < int(m.group(2)) or not all(re.match(r"[0-9a-f]{12}\Z", i) for i in ids):
        return "half an answer"
    return int(m.group(1)), [str(i) for i in ids[:PH_IDS]]


def ph_new(before, after, scores, told=()):
    """The rows of *after* that are not in *before* (rows are (initials, score)), each with the player whose final
    score it is: [(player, initials, score)], and the new rows no player of this game has.  A row with no initials
    yet is one the player has not finished."""
    old, out, rest, told = list(before), [], [], set(told)
    for who, score in after:
        if (who, score) in old:
            old.remove((who, score))
            continue
        if not who or score <= 0:
            continue
        p = next((n + 1 for n, v in enumerate(scores) if n + 1 not in told and score in v), 0)
        if p:
            told.add(p)
            out.append((p, who, score))
        else:
            rest.append((who, score))
    return out, rest


def ph_text(v):
    """Initials as text, "" for none."""
    if v is None:
        return u""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    return (u"%s" % (v,)).strip()


class Photos(object):
    """The app's photos for this game.  Its own thread asks the app; the game's thread calls tick(), which only looks
    at what has come and answers what the screen shows now."""
    LIST, SHOW, EVERY, QUIET, FADE, AHEAD, HOLD = 15.0, 7.0, 45.0, 15.0, 0.45, 6.0, 600.0
    WAIT, TRIES, GAP = 5.0, 3, 3.0

    def __init__(self, host, port, path, title, size, thread=True):
        import threading
        self.host, self.port, self.path, self.title = host, port, path, title
        self.size = max(128, min(1920, int(size[0]))), max(32, min(1080, int(size[1])))
        self.lock = threading.Lock()
        self.app = self.heard = False           # the app has the page; its list has come once since
        self.ids, self.rev, self.next, self.bad = [], None, 0, set()
        self.pic = None                         # (id, its bytes): the next one, ready
        self.shown, self.shown_at, self.fresh = None, 0.0, None
        self.attract, self.due, self.press_at, self.list_at, self.pic_at = False, 0.0, -1e9, 0.0, 0.0
        self.tries, self.said = 0, 0
        self.highs, self.high_tries, self.high_at = [], 0, 0.0      # [(until when, player, initials, the post)]
        log("photos: a high score's photo is shown between games when the app has one (the game's own high scores are read)")
        if thread:
            th = threading.Thread(target=self._run, name="pad-photos")
            th.daemon = True
            th.start()

    # -------------------------------------------------------------- its own thread
    def _run(self):
        while True:
            try:
                if not self.step(time.time()):
                    time.sleep(0.2)
            except Exception:                   # noqa: BLE001
                log("photos: %s" % traceback.format_exc())
                time.sleep(self.LIST)

    def step(self, now):
        """The one thing to ask the app for now, asked and taken in; False when there is none."""
        with self.lock:
            job = self.job(now)
        if job is None:
            return False
        kind, what = job
        if kind == "high":
            st, why, _b = http_ask(self.host, self.port, "POST", self.path, what[3], self.WAIT)
        elif kind == "list":
            st, why, body = http_ask(self.host, self.port, "GET", "/champions?game=%s&scores=table" % ph_escape(self.title),
                                     b"", self.WAIT, most=4096)
        else:
            st, why, body = http_ask(self.host, self.port, "GET", "/champions/%s/%dx%d.jpg" % ((what,) + self.size), b"",
                                     self.WAIT, most=PH_MOST)
        now = time.time()
        with self.lock:
            if kind == "high":
                self.told(what, st, why, now)
            elif kind == "list":
                self.listed(st, why, body, now)
            else:
                self.fetched(what, st, why, body, now)
        return True

    def job(self, now):
        while self.highs and now > self.highs[0][0]:
            self.highs.pop(0)
        if self.highs and self.app and now >= self.high_at:
            return "high", self.highs[0]
        if not self.attract:
            return None
        if now >= self.list_at:
            self.list_at = now + self.LIST
            return "list", None
        if self.app and self.ids and self.pic is None and self.shown is None and now >= self.pic_at and \
                self.due - now <= self.AHEAD:
            for k in range(len(self.ids)):
                one = self.ids[(self.next + k) % len(self.ids)]
                if one not in self.bad:
                    self.next = (self.next + k) % len(self.ids)
                    return "picture", one
        return None

    def listed(self, st, why, body, now):
        self.list_at = now + self.LIST
        if st != 200:
            return self.gone("the app's phone page is off" if st == 404 else "the app gave no list" if st else
                             "the app did not answer" if "timed out" in why else "the app could not be reached")
        got = ph_read(body)
        if not isinstance(got, tuple):
            return self.gone(got)
        rev, ids = got
        was, first = self.ids, not self.heard
        if not first and rev == self.rev:
            return
        at = was[self.next] if self.next < len(was) else None
        self.app = self.heard = True
        self.ids, self.rev, self.bad = ids, rev, set()
        if first:
            log("photos: the app has %d for this game; new high scores are told to it" % len(ids))
        for one in set([self.shown and self.shown[0], self.pic and self.pic[0]]):
            if one and one not in ids:
                log("photos: %s was removed" % one)
                if self.shown and self.shown[0] == one:
                    self.shown = None
                if self.pic and self.pic[0] == one:
                    self.pic = None
        self.next = ids.index(at) if at in ids else self.next if self.next < len(ids) else 0
        if not first and ids and ids[0] not in was:
            log("photos: a new one, %s" % ids[0])
            self.next, self.due, self.pic_at, self.fresh, self.tries = 0, now, 0.0, ids[0], 0
            if self.shown:                      # the one that is up fades out for it
                self.shown_at = min(self.shown_at, now - self.SHOW + self.FADE)
        if self.pic and ids[self.next] != self.pic[0]:
            self.pic = None

    def gone(self, why):
        if self.heard or self.ids:
            log("photos: none now - %s" % why)
        self.app = self.heard = False
        self.ids, self.rev, self.next, self.pic, self.shown, self.fresh, self.tries = [], None, 0, None, None, None, 0

    def fetched(self, one, st, why, body, now):
        if one not in self.ids or not self.attract:
            return
        if st == 200 and body[:2] == b"\xff\xd8" and self.ids[self.next] == one:
            self.pic, self.tries = (one, body), 0
            return
        if st == 404:                           # removed since the list came: ask for the list again
            self.list_at, self.pic_at = now, now + self.GAP
            return
        self.tries, self.pic_at = self.tries + 1, now + self.GAP
        if self.tries >= self.TRIES:
            log("photos: %s could not be fetched - %s" % (one, "half a picture" if st == 200 else why))
            self.bad.add(one)
            self.tries = 0

    def told(self, what, st, why, now):
        if 200 <= st < 300:
            log("photos: player %d's high score, %s, is told to the app" % (what[1], _log_str(what[2])))
        else:
            self.high_tries, self.high_at = self.high_tries + 1, now + self.GAP
            if self.high_tries < self.TRIES:
                return
            log("photos: a high score could not be sent - %s" % ("the app did not take it" if st else why))
        self.high_tries, self.high_at = 0, 0.0
        if what in self.highs:
            self.highs.remove(what)

    # -------------------------------------------------------------- the game's thread
    def high(self, number, player, who, score, now):
        """A new row of the game's high scores: told to the app once it has answered, forgotten after 10 minutes."""
        body = '{"source":"PAD score feed","v":1,"event":"high_score","game":%s,"game_number":%d,"player":%d,' \
               '"initials":%s,"score":%d}' % (_json_str(self.title), number, player, _json_str(who), score)
        with self.lock:
            self.highs = (self.highs + [(now + self.HOLD, player, who, body.encode("utf-8"))])[-PH_HIGHS:]

    def tick(self, now, attract, press=False):
        """What is on the screen now: (id, the picture's bytes, how much of it shows 0..1), or None."""
        with self.lock:
            if press:
                self.press_at = now
                self.over(now)
            if not attract:
                if self.attract:
                    self.attract, self.shown, self.pic = False, None, None
                return None
            if not self.attract:
                self.attract, self.due = True, now
            if self.shown and now - self.shown_at >= self.SHOW:
                self.over(now)
            if not self.shown:
                if not self.pic or now < self.due or now - self.press_at < self.QUIET:
                    return None
                self.shown, self.pic, self.shown_at, self.due = self.pic, None, now, now + self.EVERY
                if self.fresh == self.shown[0]:
                    self.fresh = None
                self.said += 1
                if self.said <= 20:
                    log("photos: %s is shown (%d of %d)" % (self.shown[0], self.next + 1, len(self.ids)))
            at = now - self.shown_at
            return self.shown + (max(0.05, min(1.0, at / self.FADE, (self.SHOW - at) / self.FADE)),)

    def over(self, now):
        """The one that is up comes off; the next one's turn, or a new one's that came meanwhile."""
        if not self.shown:
            return
        was, self.shown = self.shown, None
        if self.fresh in self.ids:
            self.next, self.due = self.ids.index(self.fresh), now
        elif self.ids:
            self.next = (self.next + 1) % len(self.ids)
            if self.ids[self.next] == was[0]:   # the only one: not fetched again
                self.pic = was


def _log_str(s):
    return s if isinstance(s, str) else s.encode("ascii", "replace")


class PhScores(object):
    """The game's own high scores, read before and after each game: a row that is new and has the final score of a
    player is that player's, with the initials the game put in it."""
    LOOK, AFTER = 1.0, 10.0

    def __init__(self, rows, tell):
        self.rows, self.tell = rows, tell       # rows(): [(initials, score)]; tell(game number, player, initials, score)
        self.before, self.practice, self.playing, self.end, self.look_at = None, False, False, None, 0.0
        self.failed = False

    def read(self):
        try:
            return [(ph_text(w), to_int(str(s), 0)) for w, s in self.rows()]
        except Exception:                       # noqa: BLE001
            if not self.failed:
                self.failed = True
                log("photos: the game's high scores could not be read - %s" % traceback.format_exc().strip().splitlines()[-1])
            return None

    def tick(self, now, fd, scores, attract):
        if fd.in_game:
            if not self.playing or self.number != fd.games:
                if self.end:
                    self.look(now)
                self.playing, self.end, self.number, self.practice, self.before = True, None, fd.games, False, self.read()
            self.practice = self.practice or PRACTICE["game"] is not None
            return
        if self.playing:
            self.playing = False
            if self.practice or self.before is None:
                return
            self.end = {"scores": [set([v]) for v in fd.scores], "told": set(), "until": 0.0}
            self.look_at = 0.0
        if not self.end:
            return
        for have, v in zip(self.end["scores"], scores):      # a score the game added to after its last ball
            have.add(v)
        if now < self.look_at:
            return
        self.look_at = now + self.LOOK
        rest = self.look(now)
        if attract:
            self.end["until"] = self.end["until"] or now + self.AFTER
            if now >= self.end["until"]:
                if rest:
                    log("photos: %d new high score(s) of the game's are no player's final score: not told" % len(rest))
                self.end = None

    def look(self, now):
        after = self.read()
        if after is None:
            return []
        out, rest = ph_new(self.before, after, self.end["scores"], self.end["told"])
        for p, who, score in out:
            self.before.append((who, score))
            self.end["told"].add(p)
            self.tell(self.number, p, who, score, now)
        return rest


def ph_rows(game):
    """[(initials, score)]: the game's high score table.  procgame's games all keep it in game_data, and its entry
    screen writes a row there only when the player has finished; Dutch Pinball gives its own (_state["ph_rows"])."""
    if _state.get("ph_rows") is not None:
        return _state["ph_rows"]()
    return [(r.get("inits"), r.get("score")) for r in game.game_data["ClassicHighScores"]]


def ph_entering(game):
    """A player's initials are being entered: _entering_initials, and the names American Pinball and Alice Cooper give
    their own entry screens (Alice Cooper's stays queued, with modestarted 0, when it is not up)."""
    if _entering_initials(game):
        return True
    try:
        if _state.get("initials") is None:
            for m in list(getattr(game.modes, "modes", None) or []):
                name = type(m).__name__.lower()
                if ("entrysequence" in name or "nameentry" in name or "highscoreentry" in name) and \
                        getattr(m, "modestarted", 1) not in (0, False):
                    return True
    except Exception:
        pass
    return False


def ph_attract(game):
    """The game is between games: its attract mode runs, and no menu, no initials and no page of ours is up."""
    page = _state.get("page")
    if _in_game(game) or _service_on(game) or ph_entering(game):
        return False
    if page is not None and (getattr(page, "open", False) or PRACTICE["open"] or page.st_up()):
        return False
    if _state.get("ph_attract") is not None:
        return bool(_state["ph_attract"]())
    try:
        modes = list(game.modes.modes)
    except Exception:
        return False
    own = getattr(game, "attract_mode", None)
    if own is not None:
        return any(m is own for m in modes)
    return any("attract" in type(m).__name__.lower() and not type(m).__name__.startswith("Pad") for m in modes)


def ph_file(data):
    """The picture as a file for a player that loads only files: in the machine's memory (/dev/shm) where it has one."""
    import tempfile
    fd, path = tempfile.mkstemp(".jpg", "pad_ph", "/dev/shm" if os.access("/dev/shm", os.W_OK) else None)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(path, 0o644)
    return path


def ph_drop(path, after=0.0):
    """Take the file away; *after* seconds, when another program may still be reading it."""
    if after:
        import threading
        t = threading.Timer(after, ph_drop, [path])
        t.daemon = True
        t.start()
        return
    try:
        os.remove(path)
    except (OSError, TypeError):
        pass


class PhLayer(object):
    """The photo over the screen of a game that draws procgame layers: one frame of the screen's size, redrawn while
    the photo fades."""

    def __init__(self, mode):
        self.mode, self.dmd = mode, AV.dmd_of(mode.game)
        self.size = _display_size(mode.game)
        self.pic = self.out = None

    def up(self, data):
        path = ph_file(data)
        try:
            a = self.dmd.Animation()
            try:
                self.pic = a.load(path, allow_cache=False).frames[0]       # its cache is a file on the machine
            except TypeError:
                self.pic = a.load(path).frames[0]
        finally:
            ph_drop(path)
        self.out = self.dmd.Frame(*self.size)

    def show(self, part):
        W, H = self.size
        self.out.fill_rect(0, 0, W, H, (0, 0, 0, 255))
        w, h = min(W, self.pic.width), min(H, self.pic.height)
        self.dmd.Frame.copy_rect(dst=self.out, dst_x=(W - w) // 2, dst_y=(H - h) // 2, src=self.pic, src_x=0, src_y=0,
                                 width=w, height=h, op="blend", alpha=int(255 * part))
        if self.mode.layer is None:
            self.mode.layer = self.dmd.FrameLayer(opaque=True, frame=self.out)

    def off(self):
        self.mode.layer = self.pic = self.out = None


class PhApiav(object):
    """The photo on American Pinball's newer games: their player loads the file and puts it on the screen, and a black
    box over it, more or less see-through, fades it."""

    def __init__(self, mode):
        self.mode, self.av, self.dmd = mode, AV.on(mode.game), AV.dmd_of(mode.game)
        self.size, self.path, self.pic = self.av.defs.size, None, None
        AV.Z.setdefault("photos", 960000)       # over the attract items

    def up(self, data):
        self.path = ph_file(data)
        self.pic = self.dmd.Animation().load(self.path).frames[0]
        self.pic.scale(None, *self.size)

    def show(self, part):
        W, H = self.size
        shade = self.dmd.Frame(W, H)
        shade.fill_rect(0, 0, W, H, (0, 0, 0, int(255 * (1 - part))))
        layers = [self.dmd.FrameLayer(True, self.pic), self.dmd.FrameLayer(False, shade)]
        self.mode.layer = self.dmd.GroupedLayer(W, H, layers, opaque=True)

    def off(self):
        self.mode.layer = None
        # the player forgets the picture: a photo is a file of its own, so no other picture on the screen shares it
        for o in self.av.screen.free.pop(("Image", self.path), []):
            self.av.send([{"setAttribute": {"id": o["id"], "deleted": True}}])
        ph_drop(self.path, 3.0)
        self.path = self.pic = None


class PhUnity(object):
    """The photo on Alice Cooper: its Unity player puts it in front of everything.  The player shows only pictures its
    own list names (config/asset_list.json), so PAD's install adds KEYS to it with FILE, which is read each time it is
    shown; it draws a picture's dot as one of its units and cannot stretch it.  The game clears that screen as its own
    modes come and go (tcpclient.unload_assets), so the photo is sent again right after.

    The player has no answer to the client's remove_image (REMOVE_IMAGE_BY_NAME is not among its commands).  What it does:
    an APPEND_IMAGE that carries a name first destroys the picture of that name, and UPDATE_IMAGE moves one.  So a photo is
    put up under the one name while it replaces the other (a picture destroyed is still found until the frame ends, so one
    name would not do), and is taken off by moving it off the screen."""
    size = 684, 384                                         # UNITY_W, UNITY_H
    KEYS, FILE = ("pad_photo_a", "pad_photo_b"), "/dev/shm/pad_photo.jpg"       # as mkspkmodes.PHOTO_ENTRIES has them
    LIST = os.path.join(os.path.dirname(_HERE), "config", "asset_list.json")

    def __init__(self, mode):
        self.tcp, self.path, self.now = unity_client(mode.game), None, 0
        clear = self.tcp.unload_assets

        def unload_assets(*a, **k):
            r = clear(*a, **k)
            if self.path:
                self.send()
            return r
        self.tcp.unload_assets = unload_assets

    def send(self):
        old, self.now = self.now, 1 - self.now
        line = "||{'cmd':'APPEND_IMAGE','name':'%s','layer':'%s','image':'%s','x':'%d','y':'%d','depth':'%d'}" % (
            self.KEYS[old], UNITY_LAYER, self.KEYS[self.now], UNITY_W // 2, UNITY_H // 2, UNITY_DEPTH - 100)
        self.tcp.server.send(line.ljust(self.tcp.BUFFER_SIZE, "#"))

    def up(self, data):
        with open(self.LIST, "rb") as f:
            if ('"%s"' % self.KEYS[0]).encode("ascii") not in f.read():
                raise ValueError("the game's list of pictures has no %s: put the modes on the machine again" % self.KEYS[0])
        with open(self.FILE + ".new", "wb") as f:
            f.write(data)
        os.chmod(self.FILE + ".new", 0o644)
        os.rename(self.FILE + ".new", self.FILE)
        self.path = self.FILE
        self.send()

    def show(self, part):
        pass

    def off(self):
        if self.path is None:                                   # it never went up
            return
        self.path = None
        for k in self.KEYS:
            self.tcp.update_image(k, -10 * UNITY_W, UNITY_H // 2, UNITY_LAYER)
        import threading
        t = threading.Timer(3.0, self.forget)                   # the player may still be reading it
        t.daemon = True
        t.start()

    def forget(self):
        if self.path is None:                                   # no other photo went up meanwhile
            ph_drop(self.FILE)


def make_photos(game, fd, base=None, screen=None):
    """The mode that shows the photos (once, from join); *base* and *screen* are Dutch Pinball's."""
    if base is None:
        from procgame.game.advancedmode import AdvancedMode as base
    if screen is None:
        screen = PhUnity if unity_client(game) is not None else PhApiav if AV.on(game) is not None else PhLayer
    return AV.mode_class(game, _photos_class(base), "photos")(game, fd, screen)


def _photos_class(base):
    class PadPhotos(base):
        """Champion photos: over everything of the game's while it waits for a player, gone at any button."""

        def __init__(self, game, fd, screen):
            super(PadPhotos, self).__init__(game=game, priority=PRIORITY + 60, mode_type=getattr(base, "System", 1))
            self.layer = None
            self.fd, self.press, self.up, self.part, self.failed = fd, False, None, None, set()
            self.screen = screen(self)
            self.photos = Photos(fd.host, fd.port, fd.path, fd.title, self.screen.size)
            self.scores = PhScores(lambda: ph_rows(self.game), self.photos.high)
            q = getattr(game, "modes", None)
            if q is not None and self not in q:
                q.add(self)

        def handle_event(self, event):
            """Every switch the game hears comes by here first; a button is kept for the next tick."""
            try:
                if event["type"] in (1, 3):
                    name = self.game.switches[event["value"]].name
                    if PH_BUTTON.search(name) and "eos" not in name.lower():
                        self.press = True
                        self.look(time.time())
            except Exception:
                pass
            return super(PadPhotos, self).handle_event(event)

        def mode_tick(self):
            try:
                now = time.time()
                attract = self.look(now)
                self.scores.tick(now, self.fd, _all_scores(self.game), attract)
            except Exception:
                log("photos: %s" % traceback.format_exc())
                self.down()

        def look(self, now):
            """What the screen shows brought up to now; True while the game waits for a player."""
            press, self.press = self.press, False
            attract = ph_attract(self.game)
            got = self.photos.tick(now, attract, press)
            if got is None or got[0] in self.failed:
                self.down()
                return attract
            one, data, part = got
            try:
                if self.up != one:
                    self.down()
                    self.up = one
                    self.screen.up(data)
                part = int(part * 16) / 16.0            # a fade is 16 steps: each is sent or drawn once
                if part != self.part:
                    self.part = part
                    self.screen.show(part)
            except Exception:
                log("photos: %s cannot be drawn - %s" % (one, traceback.format_exc().strip().splitlines()[-1]))
                self.failed.add(one)
                self.down()
            return attract

        def down(self):
            if self.up is None:
                return
            self.up = self.part = None
            self.screen.off()
    return PadPhotos


class Feed(object):
    TRIES, GAP, WAIT, LIVE_WAIT, LIVE_HOLD, SCORE_GAP = 3, 10.0, 5.0, 1.5, 5.0, 0.5

    def __init__(self, url, host, port, path, title, port_name, live):
        import threading
        self.url, self.host, self.port, self.path = url, host, port, path
        self.title, self.port_name, self.live = title, port_name, live
        self.games = self.seq = 0
        self.in_game = False
        self.scores, self.players, self.player, self.ball = [0, 0, 0, 0], 0, 0, 0
        self.sent, self.running = None, []  # PAD-2633: the players and scores last sent live; the modes said to run
        self.challenge = None
        self.coop = 0                       # PAD-2137: the game's co-op style (1 co-op, 2 teams), set at its start
        self.comp = 0                       # PAD-2131: a competition game, set at its start
        self.campaign = self.team = self.machine = self.key = ""      # PAD-2137: online co-op (make_feed)
        self.counts, self.count_order, self.counts_full_said = {}, [], False
        self.score_at, self.hold_until = 0.0, 0.0
        self.t0 = time.time()
        self.queue = []
        self.names = Names(host, port) if live else None              # PAD-2467
        self.chat = None                                              # PAD-2580 (join_chat)
        self.cv = threading.Condition()
        th = threading.Thread(target=self._run, name="pad-score-feed")
        th.daemon = True
        th.start()

    # -------------------------------------------------------------- what the game does
    def game_start(self, challenge=None):
        if self.in_game:
            log("score feed: game %d started over before its end - not reported" % self.games)
        self.games += 1
        self.in_game = True
        self.scores, self.players, self.player, self.ball = [0, 0, 0, 0], 1, 0, 0
        self.running = []
        self.challenge = challenge
        self.coop = 0
        self.comp = 0
        self.counts, self.count_order, self.counts_full_said = {}, [], False     # PAD-2137: each game from nothing
        if self.names:
            self.names.game_start()
        self._live("game_start")

    def ball_start(self, player, ball, scores, players):
        if not self.in_game:
            return
        self.read(scores, players)
        was = self.player
        self.player, self.ball = player, ball
        if was and player != was:
            self._live("player_change")
        self._live("ball_start")
        if self.names:
            self.names.ball_start(player)

    def ball_end(self, scores, players):
        if self.in_game:
            self.read(scores, players)
            self._live("ball_end")

    def tick(self, scores, players):
        """Each tick in a game: the scores, and a live ``score`` event at most twice a second while they change. One the
        gap held back goes out when the gap is over (PAD-2633)."""
        if not self.in_game:
            return
        self.read(scores, players)
        if self.live and self.sent != (self.players, self.scores) and time.time() - self.score_at >= self.SCORE_GAP:
            self._live("score")

    def modes(self, names):
        """PAD-2633: the names of our modes running now: a live event for each that started or ended since."""
        if not self.in_game or not self.live:
            return
        for n in [n for n in self.running if n not in names]:
            self.running.remove(n)
            self._live("mode_end", n)
        for n in names:
            if n not in self.running:
                self.running.append(n)
                self._live("mode_start", n)

    def result(self, name, player, points, won):
        """PAD-2750: a run of a mode of ours ended: whose it was (1 to 4), its points, and whether it was won. Sent before
        the run's mode_end, on a board or not, with a handicap or not. A practice game's runs are nobody's."""
        if self.in_game and PRACTICE["game"] is None:
            self._live("mode_result", name, max(1, min(4, player)), ',"won":%s,"points":%d' % (
                "true" if won else "false", max(0, int(points))))

    def game_end(self, scores, players):
        if not self.in_game:
            return
        self.read(scores, players)
        self.modes([])                                   # PAD-2633: a mode's end goes out before the game's
        self.in_game = False
        self._live("game_end")
        if PRACTICE["game"] is not None:                 # PAD-2132
            log("score feed: game %d was a practice game - not posted" % self.games)
            return
        body = self.report_json()
        self._put(("report", self.games, body))

    def read(self, scores, players):
        """Keep the highest score seen for each player (a game empties its players as it ends); True if one rose."""
        rose = False
        for n, v in enumerate((scores or [])[:4]):
            v = to_int(str(v), 0)
            if v > self.scores[n]:
                self.scores[n], rose = v, True
        self.players = max(self.players, min(4, int(players or 0)), len([v for v in self.scores if v > 0]))
        return rose

    # -------------------------------------------------------------- what it posts
    def _scores(self):
        return "[%s]" % ",".join(str(v) for v in self.scores[:max(1, self.players)])

    def _names(self):
        return self.names.json(self.players) if self.names else ""

    def _time(self):
        t = int(time.time())
        return str(t) if t > 1000000000 else "null"

    def game_type(self):
        if self.challenge:
            return "challenge"
        if getattr(self, "comp", 0):                                  # PAD-2131: Stern's word
            return "competition"
        if self.coop and self.players >= 2:              # PAD-2137: Stern's words
            return "cooperation" if self.coop == 1 else "team"
        return "standard"

    def report_json(self):
        body = ('{"source":"PAD score feed","game":%s,"port":%s,"game_number":%d,"game_type":"%s","challenge":%s,'
                '"time":%s,"players":%d,"scores":%s%s,"insider":null}' % (
                    _json_str(self.title), _json_str(self.port_name), self.games,
                    self.game_type(), _json_str(self.challenge), self._time(),
                    max(1, self.players), self._scores(), self._names()))
        return online_json(body, self.campaign, self.team, self.machine, self.key,
                           [(k, self.counts[k]) for k in self.count_order])

    def online_add(self, name, n):
        """PAD-2137: add *n* to this game's count *name* (a mode's online line); False when it is not kept (no game
        in play, a bad name, or this game has 8 counts already)."""
        if not self.in_game:
            return False
        if not _ONLINE_NAME.match(name or "") or (name not in self.counts and len(self.counts) >= ONLINE_MAX):
            if not self.counts_full_said:
                self.counts_full_said = True
                log('online co-op: count "%s" not kept - %s' % (
                    (name or "")[:30], "this game has 8 counts already" if _ONLINE_NAME.match(name or "")
                    else "a count's name is letters, digits, _ - ."))
            return False
        if name not in self.counts:
            self.counts[name] = 0
            self.count_order.append(name)
        self.counts[name] += int(n)
        return True

    def live_json(self, event, mode=None, player=0, run=""):
        self.seq += 1
        return ('{"source":"PAD score feed","event":"%s","seq":%d,"game":%s,"game_number":%d,"ms":%d,"time":%s,'
                '"players":%d,"player":%d,"ball":%d,"scores":%s%s%s}' % (
                    event, self.seq, _json_str(self.title), self.games, int((time.time() - self.t0) * 1000),
                    self._time(), max(1, self.players), player or max(1, self.player), self.ball, self._scores(),
                    self._names(), "" if mode is None else ',"mode":%s,"kind":"card"%s' % (_json_str(mode), run)))

    def _live(self, event, mode=None, player=0, run=""):
        """*player*: whose event it is, 0 for the player up. *run*: how a mode's run went, as JSON fields."""
        if not self.live:
            return
        if event == "score":
            self.score_at = time.time()
        self.sent = (self.players, list(self.scores))
        self._put(("live", event, self.live_json(event, mode, player, run)))

    def _put(self, item):
        with self.cv:
            if len(self.queue) >= 64:                       # full: the oldest live event makes room
                for i, q in enumerate(self.queue):
                    if q[0] == "live":
                        del self.queue[i]
                        break
                else:
                    if item[0] == "live":
                        return
            self.queue.append(item)
            self.cv.notify()

    def post(self, body, wait):
        return http_post(self.host, self.port, self.path, body, wait)

    def _run(self):
        while True:
            with self.cv:
                while not self.queue:
                    self.cv.wait()
                item = self.queue.pop(0)
            if item[0] == "live":
                if time.time() < self.hold_until:
                    if item[1] == "game_start":
                        self.names.forget("the app cannot be reached")
                    continue
                st, why, got = http_ask(self.host, self.port, "POST", self.path, item[2].encode("utf-8"),
                                        self.LIVE_WAIT, "X-PAD-Names: plain\r\nX-PAD-Chat: 1\r\n" +
                                        ("X-PAD-Levels: 1\r\n" if LEVELS["hc_on"] else ""))
                self.names.answered(item[1], st, got)
                if self.chat is not None:
                    self.chat.answered(st, got)
                if not 200 <= st < 300:
                    self.hold_until = time.time() + self.LIVE_HOLD
                    log("score feed: a live event not taken - %s (the next ones wait 5 s)" % why)
                continue
            _k, number, body = item
            for n in range(1, self.TRIES + 1):
                st, why = self.post(body, self.WAIT)
                if 200 <= st < 300:
                    log("score feed: game %d posted to %s (HTTP %d): %s" % (number, self.url, st, body))
                    break
                log("score feed: game %d not taken on try %d of %d - %s" % (number, n, self.TRIES, why))
                if n < self.TRIES:
                    time.sleep(self.GAP)
            else:
                log("score feed: game %d DROPPED after %d tries" % (number, self.TRIES))


def online_json(body, campaign, team, machine, key, counts):
    """PAD-2137: online co-op's fields after a report's "insider", as Stern's (tools/jjp_emu/jjp_feed.c
    feed_online_json): the campaign, team, machine and join key (with a campaign), then the game's counts (with a
    campaign, or any count)."""
    if not campaign and not counts:
        return body
    out = body[:-1]
    if campaign:
        out += ',"campaign":%s,"team":%s,"machine":%s,"key":%s' % (
            _json_str(campaign), _json_str(team), _json_str(machine), _json_str(key))
    out += ',"counts":{%s}' % ",".join("%s:%d" % (_json_str(k), v) for k, v in counts[:ONLINE_MAX])
    return out + "}"


def join_chat(rt, game, fd, ops=None, glass=None):
    """PAD-2580: the vote in a streamer's chat, asked for once the app says (in its answer to a live event) that it has
    votes on.  Without a live feed, or when the game will not have it, the game plays as it is."""
    try:
        c = CHAT.join(rt, game, fd, globals(), log, ops, glass)
        rt.pad_chat = c
        if c is not None:
            fd.chat = c
    except Exception:
        rt.pad_chat = None
        log("chat: off - %s" % traceback.format_exc())


def join_room(snd, mode_dir):
    """PAD-2529: the room lights scorefeed.cfg asks for (padlights_proc.py), or None.  *snd*: the game's sound
    controller, whose plays are listened to for the jackpots' sounds."""
    try:
        rl = _state["room"] = RL.make(mode_dir, log)
        if rl is not None and rl.sounds and snd is not None:
            _hear(snd, rl)
        return rl
    except Exception:
        log("room lights: off - %s" % traceback.format_exc())
        return None


def _hear(snd, rl):
    def wrapped(f, own):
        def wrap(*a, **k):
            for key in (a[own:own + 1] or list(k.values())):
                rl.sound(key)
            return f(*a, **k)
        return wrap
    for nm in ("play", "play_voice", "play_music"):
        if nm in getattr(snd, "__dict__", {}):          # its own already (padapiav.py's)
            setattr(snd, nm, wrapped(getattr(snd, nm), 0))
        elif hasattr(type(snd), nm):                    # the class: its own calls to itself are heard too
            setattr(type(snd), nm, wrapped(getattr(type(snd), nm), 1))


def make_feed(mode_dir):
    """The score feed scorefeed.cfg in the mode folder asks for, or None (no file, ``off``, or an address the
    machine cannot post to: said in the log)."""
    path = os.path.join(mode_dir, FEED_CFG)
    if not os.path.isfile(path):
        return None
    url, title, port_name, live, off = "", "", "", False, False
    online = {"online": "", "team": "", "machine": "", "key": ""}      # PAD-2137: online co-op
    for raw in _read(path).splitlines():
        ln = raw.strip()
        w = ln.split(None, 1)
        if len(w) == 2 and w[0] in online:
            online[w[0]] = w[1].strip()[:47 if w[0] == "key" else 31]
        elif ln.startswith("feed "):
            url = ln[5:].strip()
        elif ln.startswith("title "):
            title = ln[6:].strip()
        elif ln.startswith("port "):
            port_name = ln[5:].strip()
        elif ln == "live":
            live = True
        elif ln == "off":
            off = True
    if off:
        log("score feed: off (scorefeed.cfg says so)")
        return None
    if not url:
        log("score feed: scorefeed.cfg names no address - nothing is sent")
        return None
    import re
    m = re.match(r"^http://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(/[^\s]*)?$", url)
    if not m or not all(0 <= int(x) <= 255 for x in m.group(1).split(".")) or not 0 < int(m.group(2) or 80) < 65536:
        log("score feed: %s is not an http:// address with an IPv4 server - nothing is sent" % url)
        return None
    fd = Feed(url, m.group(1), int(m.group(2) or 80), m.group(3) or "/", title or "Spooky game",
              port_name or "", live)
    fd.campaign, fd.team, fd.machine, fd.key = online["online"], online["team"], online["machine"], online["key"]
    _state["feed"] = fd
    log("score feed: armed - each game's scores to %s%s" % (url, " (and the live events)" if live else ""))
    if fd.campaign:
        log('score feed: online co-op - campaign "%s", team "%s", machine "%s"%s' % (
            fd.campaign, fd.team, fd.machine, ", with a join key" if fd.key else ""))
    return fd


# ============================================================================ mode boards (PAD-2293)
# A mode a group shares can have a board: a page on a server of the group's own (pinball_decryptor/mode_board_server.py)
# that ranks each machine by its best run.  scorefeed.cfg has a line for each board this machine joined:
#   board <http://a.b.c.d[:port][/path]>|<board id>|<the machine's key>|<the mode's rules>|<machine>|<mode>
# At a game's end each board whose mode was played gets one signed post, apart from the feed's report.  The contract is
# tools/jjp_emu/mode_board.h's.  The key is never sent and never logged.
#
# PAD-2629: a board can be a challenge of the week, modes that take turns, a week each (Weeks, below):
#   weekly <board id>|<the week it began>|<how many modes take turns>
#   weekmode <board id>|<which turn, from 0>|<the mode's rules>|<mode>
BOARDS_MAX, BOARD_POINTS, BOARD_SECONDS = 4, 10 ** 13, 86400
BOARD_WHY = {403: "the board does not know this machine or its key",
             409: "this copy of the mode has other rules than the board's",
             422: "the run does not count on this board", 429: "too many posts at once"}
WEEK_MODES, WEEK_FILE = 12, "pad_weekly.txt"


def _sha_tables():
    """SHA-256's constants: the first 32 bits of the fraction of the first 64 primes' cube and first 8's square roots."""
    primes, n = [], 2
    while len(primes) < 64:
        if all(n % q for q in primes):
            primes.append(n)
        n += 1

    def root(v, k):                                  # the whole k-th root of v, by halving
        lo, hi = 0, 1 << (v.bit_length() // k + 1)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if mid ** k <= v else (lo, mid - 1)
        return lo
    return ([root(q << 96, 3) & 0xffffffff for q in primes], [root(q << 64, 2) & 0xffffffff for q in primes[:8]])


_SHA = {}


def sha256(data):
    """SHA-256 of *data* (a bytearray), as one.  By hand: some of these games carry a Python with no hashlib."""
    if not _SHA:
        _SHA["k"], _SHA["h"] = _sha_tables()
    k, h, full = _SHA["k"], list(_SHA["h"]), 0xffffffff
    msg = bytearray(data) + bytearray([0x80]) + bytearray((55 - len(data)) % 64)
    msg += bytearray([(len(data) * 8 >> s) & 255 for s in range(56, -8, -8)])
    for at in range(0, len(msg), 64):
        w = [msg[at + i] << 24 | msg[at + i + 1] << 16 | msg[at + i + 2] << 8 | msg[at + i + 3] for i in range(0, 64, 4)]
        for i in range(16, 64):
            x, y = w[i - 15], w[i - 2]
            w.append((w[i - 16] + w[i - 7] + ((x >> 7 | x << 25) & full ^ (x >> 18 | x << 14) & full ^ x >> 3)
                      + ((y >> 17 | y << 15) & full ^ (y >> 19 | y << 13) & full ^ y >> 10)) & full)
        a, b, c, d, e, f, g, z = h
        for i in range(64):
            t = (z + ((e >> 6 | e << 26) & full ^ (e >> 11 | e << 21) & full ^ (e >> 25 | e << 7) & full)
                 + (e & f ^ ~e & full & g) + k[i] + w[i])
            u = ((a >> 2 | a << 30) & full ^ (a >> 13 | a << 19) & full ^ (a >> 22 | a << 10) & full) + (a & b ^ a & c ^ b & c)
            a, b, c, d, e, f, g, z = (t + u) & full, a, b, c, (d + t) & full, e, f, g
        h = [(p + q) & full for p, q in zip(h, (a, b, c, d, e, f, g, z))]
    return bytearray([v >> s & 255 for v in h for s in (24, 16, 8, 0)])


def hmac_hex(key, body):
    """The hex HMAC-SHA256 of *body* under the 32-byte *key* (RFC 2104)."""
    key = bytearray(key) + bytearray(32)
    inner = sha256(bytearray([b ^ 0x36 for b in key]) + bytearray(body))
    return "".join("%02x" % b for b in sha256(bytearray([b ^ 0x5c for b in key]) + inner))


def _text(v):
    return v if isinstance(v, type(u"")) else v.decode("utf-8", "replace")


def board_line(text):
    """What follows ``board `` on a scorefeed.cfg line, as a dict; ValueError says what is wrong (never the key)."""
    p = [x.strip() for x in _text(text).split("|", 5)]
    if len(p) != 6 or not all(p):
        raise ValueError("the line is not one the app writes")
    if not re.match(r"^[0-9a-f]{16}$", p[1]) or not re.match(r"^[0-9a-f]{64}$", p[2]) or not re.match(r"^[0-9a-f]{16}$", p[3]):
        raise ValueError("its id, rules or key is not one")
    m = re.match(r"^http://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(/[^\s]*)?$", p[0])
    if not m or not all(int(x) <= 255 for x in m.group(1).split(".")) or not 0 < int(m.group(2) or 80) < 65536:
        raise ValueError("its address is not an http:// one with an IPv4 server")
    return {"host": str(m.group(1)), "port": int(m.group(2) or 80), "path": str(m.group(3) or "/"), "id": str(p[1]),
            "key": bytearray(int(p[2][i:i + 2], 16) for i in range(0, 64, 2)), "rules": str(p[3]), "machine": p[4], "mode": p[5]}


def _last_board(boards, text, count):
    """The fields of a weekly line, whose board has to be the last one kept (one left out takes its lines with it)."""
    p = _text(text).split("|", count - 1)
    if not boards or p[0].strip() != boards[-1]["id"]:
        raise ValueError("its board is not on the line before")
    return [x.strip() for x in p]


def weekly_line(boards, text):
    p = _last_board(boards, text, 3)
    if len(p) != 3 or not all(re.match(r"^\d{1,6}$", x) for x in p[1:]) or int(p[1]) < 1 or not 2 <= int(p[2]) <= WEEK_MODES:
        raise ValueError("the line is not one the app writes")
    boards[-1].update(first=int(p[1]), n=int(p[2]), week=0, turns={}, mode=u"")       # nothing counts until the week is known


def weekmode_line(boards, text):
    if not boards or not boards[-1].get("n") or _text(text).split("|")[0].strip() != boards[-1]["id"]:
        raise ValueError("its board is not a weekly one")
    p = _last_board(boards, text, 4)
    if (len(p) != 4 or not re.match(r"^\d{1,2}$", p[1]) or int(p[1]) >= boards[-1]["n"]
            or not re.match(r"^[0-9a-f]{16}$", p[2]) or not p[3]):
        raise ValueError("the line is not one the app writes")
    boards[-1]["turns"][int(p[1])] = (p[3], str(p[2]))


class Boards(object):
    TRIES, GAP, WAIT = 3, 10.0, 5.0

    def __init__(self, boards, title, port_name, week_file=None):
        import threading
        self.mu, self.unsent, self.unsent_at = threading.RLock(), 0, 0.0        # PAD-2629: the week turns under mu
        self.boards, self.title, self.port_name = boards, title, port_name
        self.games, self.in_game, self.said = 0, False, 0
        self.best, self.scores, self.players, self.kind = {}, [0] * 4, 0, 0
        self.comp = 0
        self.queue, self.cv = [], threading.Condition()
        th = threading.Thread(target=self._run, name="pad-mode-boards")
        th.daemon = True
        th.start()
        self.weeks = Weeks(self, week_file) if any(b.get("n") for b in boards) else None

    def game_start(self, coop=0, comp=0):
        with self.mu:
            self.games += 1
            self.in_game, self.kind, self.comp = True, coop, comp
            self.best, self.scores, self.players = {}, [0] * 4, 1

    def read(self, scores, players):
        """The highest score seen for each player: a game empties its players as it ends."""
        if self.in_game:
            for n, v in enumerate((scores or [])[:4]):
                self.scores[n] = max(self.scores[n], v)
            self.players = max(self.players, min(4, int(players or 0)))

    def result(self, name, player, points, won, seconds, no=None):
        """A run of mode *name* by *player* (1 up) ended.  *no*: why it does not count.  The player's best is kept."""
        name = _text(name)
        ids = set(b["id"] for b in self.boards if b["mode"] == name)      # two groups can share one mode
        if not ids or not self.in_game or not 1 <= player <= 4:
            return False
        if no:
            if self.said != self.games:
                self.said = self.games
                log("mode boards: player %d's run of %s does not count - %s" % (player, _shown(name), no))
            return False
        run = (min(max(int(points), 0), BOARD_POINTS), bool(won), min(max(int(seconds), 0), BOARD_SECONDS))
        new = False
        for i in ids:
            old = self.best.setdefault(i, {}).get(player)
            if old is None or run[:2] > old[:2]:
                self.best[i][player] = run
                new = True
        if new:
            log("mode boards: player %d's best run of %s this game: %d, %d s%s" % (
                player, _shown(name), run[0], run[2], ", won" if won else ""))
        return True

    def game_end(self, scores, players, practice=False):
        if not self.in_game:
            return
        self.read(scores, players)
        with self.mu:
            self._game_over(practice)
            self.in_game = False

    def _game_over(self, practice):
        if not self.best or practice:
            return
        if self.kind and self.players >= 2:
            log("mode boards: game %d was a %s game - its runs are not for a board" % (
                self.games, "cooperation" if self.kind == 1 else "team"))
            return
        run = "".join("%02x" % c for c in bytearray(os.urandom(16)))
        for b in self.boards:
            if b["id"] in self.best:
                self._put((dict(b), self.games, self.body(b, run)))

    def body(self, b, run):
        t, best = int(time.time()), self.best[b["id"]]
        n = max([self.players] + list(best))
        return ('{"source":"PAD mode board","v":1,"board":"%s","machine":%s,"rules":"%s",%s"mode":%s,"game":%s,"port":%s,'
                '"game_number":%d,"game_type":"%s","time":%d,"run":"%s","scores":[%s],"results":[%s]}' % (
                    b["id"], _json_str(b["machine"]), b["rules"], '"week":%d,' % b["week"] if b.get("n") else "",
                    _json_str(b["mode"]), _json_str(self.title),
                    _json_str(self.port_name), self.games, "competition" if self.comp else "standard",
                    t if t > 1000000000 else 0, run, ",".join(str(int(v)) for v in self.scores[:n]),
                    ",".join('{"player":%d,"points":%d,"won":%s,"seconds":%d}' % (
                        p, best[p][0], "true" if best[p][1] else "false", best[p][2]) for p in sorted(best))))

    def _put(self, item):
        with self.cv:
            if len(self.queue) < 16:
                self.queue.append(item)
                self.unsent, self.unsent_at = self.unsent + 1, _mono()
                self.cv.notify()
            else:
                log("mode boards: game %d DROPPED - 16 posts wait already" % item[1])

    def _run(self):
        while True:
            with self.cv:
                while not self.queue:
                    self.cv.wait()
                b, number, body = self.queue.pop(0)
            try:
                self.send(b, number, body)
            except Exception:                               # the next post still goes
                log("mode boards: %s" % traceback.format_exc())
            with self.cv:
                self.unsent, self.unsent_at = self.unsent - 1, _mono()

    def send(self, b, number, body):
        """Up to 3 tries: a server that said no is not asked again, one that is not there (or busy) is."""
        data = body.encode("ascii")
        sign, name = hmac_hex(b["key"], data), _shown(b["mode"])
        for n in range(1, self.TRIES + 1):
            st, why = http_post(b["host"], b["port"], b["path"], data, self.WAIT, sign)
            if 200 <= st < 300:
                log("mode boards: game %d posted to the board of %s at http://%s:%d (HTTP %d): %s" % (
                    number, name, b["host"], b["port"], st, body))
                if self.weeks is not None:
                    self.weeks.posted(b["id"])
                return
            again = n < self.TRIES and (not st or st >= 500 or st == 429)
            log("mode boards: game %d not taken by the board of %s on try %d of %d - %s (HTTP %d)%s" % (
                number, name, n, self.TRIES, BOARD_WHY.get(st, "the server refused it") if st else why, st,
                "" if again else " - DROPPED"))
            if not again:
                return
            time.sleep(self.GAP)


def _mono():
    """Seconds that no setting of the clock moves (Python 2 has no time.monotonic; os.times does it on Linux)."""
    return time.monotonic() if hasattr(time, "monotonic") else os.times()[4] or time.time()


def _wk_words(v, most):
    """What a card can letter: capitals, digits and the plain signs."""
    return u"".join(c for c in _text(v) if u" " <= c <= u"~").upper().strip()[:most].strip()


def _wk_top(text):
    """``<week>|<points>|<machine>|<mode>`` as (week, points, who, mode), or None."""
    p = text.split(u"|", 3)
    if len(p) != 4 or not re.match(r"^\d{1,6}$", p[0]) or not re.match(r"^\d{1,18}$", p[1]) or int(p[0]) < 1:
        return None
    who = _wk_words(p[2], 20)
    return (int(p[0]), int(p[1]), who, _wk_words(p[3], 39)) if who else None


def _wk_name(name):
    """A mode's name as the weekly lines are matched to it: 39 letters, whatever their case."""
    return _text(name or "")[:39].upper()


class Weeks(object):
    """PAD-2629: the challenge of the week, as tools/jjp_emu/jjp_week.h has it: which week it is, whose turn that makes it,
    what the board's server says of it (GET .../board/<id>/week.txt) and the words of the attract card.  The week turns on
    Monday 00:00 by the machine's own clock, never during a game, while a run is on its way, or under an open start menu.
    A clock never set, or over a day and a half off, is put right by the server's time (for this alone)."""
    TOPS, POLL, LOOK, EVERY, RETRY, WAIT, UNSENT, SKEW = 4, 0.5, 2.0, 600.0, 60.0, 6.0, 300.0, 129600

    def __init__(self, bd, path):
        import threading
        self.bd, self.mu, self.path = bd, bd.mu, path
        self.boards = [b for b in bd.boards if b.get("n")]
        self.tops = dict((b["id"], []) for b in self.boards)
        self.due = dict((b["id"], _mono()) for b in self.boards)
        self.week, self.skew, self.skewed, self.wall, self.looked, self.trouble = None, None, False, None, None, False
        self.kept()
        log("weekly challenge: on - the leader and last week's winner are shown between games")
        th = threading.Thread(target=self._run, name="pad-weekly")
        th.daemon = True
        th.start()

    # ---- the tops, kept in a file so a machine without its network still shows them
    def kept(self):
        if not self.path or not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "rb") as f:
                for ln in f.read(8192).decode("latin-1").splitlines():
                    t = self.tops.get(str(ln[:16])) if ln[16:17] == u" " else None
                    one = _wk_top(ln[17:])
                    if t is not None and one and len(t) < self.TOPS:
                        t.append(one)
        except Exception as e:
            log("weekly challenge: %s could not be read (%s)" % (self.path, e))

    def keep(self):
        if not self.path:
            return
        try:
            tmp = self.path + ".new"
            with open(tmp, "wb") as f:
                f.write(u"".join(u"%s %d|%d|%s|%s\n" % ((b["id"],) + t) for b in self.boards
                                 for t in self.tops[b["id"]]).encode("ascii"))
                f.flush()
                os.fsync(f.fileno())
            getattr(os, "replace", os.rename)(tmp, self.path)
        except Exception:
            log("weekly challenge: %s could not be written" % self.path)

    def top(self, b, week):
        return next((t for t in self.tops[b["id"]] if t[0] == week), None)

    # ---- the week
    def now(self):
        """The week it is; 0 when nobody knows."""
        wall, mono = time.time(), _mono()
        if self.wall is not None:                       # the clock was put forward or back: the server's say is old
            moved = int(wall - self.wall[0] - (mono - self.wall[1]))
            if abs(moved) > 3600:
                log("weekly challenge: the machine's clock moved by %d seconds" % moved)
                self.skew = None
                self.due = dict.fromkeys(self.due, mono)
        self.wall = (wall, mono)
        is_set = time.localtime(wall).tm_year >= 2024
        skewed = self.skew is not None and (not is_set or abs(self.skew) > self.SKEW)
        if skewed != self.skewed:
            self.skewed = skewed
            log("weekly challenge: the machine's clock is %d seconds off the server's - the week goes by the server's" % self.skew
                if skewed else "weekly challenge: the week goes by the machine's clock (%d seconds off the server's)" % (self.skew or 0))
        if not skewed and not is_set:
            return 0
        t = time.localtime(wall + self.skew if skewed else wall)
        if t.tm_year < 2024:
            return 0
        import calendar
        return (calendar.timegm((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0)) // 86400 + 3) // 7

    def look(self):
        week = self.now()
        if week == self.week:
            return
        self.week = week
        if not week:
            log("weekly challenge: the machine's clock was never set - every mode is offered and none counts until the "
                "board's server answers")
        for b in self.boards:
            b["week"], b["mode"] = week, u""
            self.bd.best.pop(b["id"], None)
            self.due[b["id"]] = _mono()
            if not week:
                continue
            turn = (week - b["first"]) % b["n"]
            if turn in b["turns"]:
                b["mode"], b["rules"] = b["turns"][turn]
            log("weekly challenge: week %d has %s (turn %d of %d), its best run goes to http://%s:%d as %s" % (
                week, _shown(b["mode"]) or "a mode this machine does not have", turn + 1, b["n"], b["host"], b["port"],
                _shown(b["machine"])))
            won = self.top(b, week - 1)
            if won:
                log("weekly challenge: last week's winner is %s with %d" % (_shown(won[2]), won[1]))

    def hold(self, name):
        """Why mode *name* may not start now: another mode has the week; None when it may."""
        name, waits = _wk_name(name), False
        if not name:
            return None
        with self.mu:
            for b in self.boards:
                if b["week"]:
                    if b["mode"] and _wk_name(b["mode"]) == name:
                        return None
                    waits = waits or any(_wk_name(m) == name for m, _r in b["turns"].values())
        return "it waits for its week" if waits else None

    # ---- the board's server
    def _run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log("weekly challenge: %s" % traceback.format_exc())
            time.sleep(self.POLL)

    def tick(self):
        bd, now = self.bd, _mono()
        if bd.in_game:
            return
        if self.looked is None or now - self.looked >= self.LOOK:
            with bd.cv:
                wait = bd.unsent > 0 and now - bd.unsent_at < self.UNSENT
            if not wait and not PRACTICE["open"]:
                with self.mu:
                    if not bd.in_game:
                        self.looked = now
                        self.look()
        b = next((b for b in self.boards if now >= self.due[b["id"]]), None)
        if b is not None:
            self.ask(b)

    def ask(self, b):
        st, _why, got = http_ask(b["host"], b["port"], "GET", "%sboard/%s/week.txt" % (
            b["path"][:b["path"].rindex("/") + 1], b["id"]), b"", self.WAIT, most=2000)
        why = ("it does not keep this board" if st == 404 else "it did not answer" if not st else "it refused" if st != 200
               else "half an answer" if not got else None)
        when, tops = 0, []
        if why is None:
            lines = got.decode("latin-1").splitlines()
            m = re.match(r"^PADWEEK1 \d{1,6}\|(\d{1,10})$", lines[0]) if lines else None
            when = int(m.group(1)) if m else 0
            if not 0 < when <= 0x7fffffff:
                why = "the answer is no week's scores"
            tops = [t for t in (_wk_top(ln[4:]) for ln in lines[1:] if ln.startswith(u"top ")) if t][:self.TOPS]
        with self.mu:
            if why:
                self.due[b["id"]] = _mono() + self.RETRY
                if not self.trouble:
                    log("weekly challenge: http://%s:%d gave no scores - %s" % (b["host"], b["port"], why))
                self.trouble = True
                return
            self.trouble, self.due[b["id"]], self.skew = False, _mono() + self.EVERY, when - int(time.time())
            if tops != self.tops[b["id"]]:
                self.tops[b["id"]] = tops
                for t in tops:
                    log("weekly challenge: week %d's best is %s with %d, %s" % (t[0], _shown(t[2]), t[1], _shown(t[3])))
                self.keep()

    def posted(self, bid):
        """A run of ours is on the board: its leader may be another now."""
        with self.mu:
            if bid in self.due:
                self.due[bid] = _mono()

    # ---- the attract card
    def items(self):
        """An attract item a weekly board (load_attract's text kind); its words are made as it comes up."""
        return [{"kind": 2, "file": "", "lines": [], "secs": 8.0, "week": b} for b in self.boards]

    def card(self, b):
        """This week's mode and its leader, then last week's winner; [] while the week is not known."""
        with self.mu:
            if not self.week:
                return []
            t, won = self.top(b, self.week), self.top(b, self.week - 1)
            mode, out = b["mode"] or (t[3] if t else u""), []
            if mode:
                out = [u"THIS WEEK: " + _wk_words(mode, 39), u"%s  %s" % (t[2], commas(t[1])) if t else u"NO SCORE YET"]
            if won:
                out += [u"LAST WEEK'S WINNER", u"%s  %s" % (won[2], commas(won[1]))]
            return [str(x) for x in out]


def week_hold(name):
    """Why mode *name* may not start: it takes turns on a weekly board and it is another mode's week; None when it may."""
    w = getattr(_state.get("boards"), "weeks", None)
    return w.hold(name) if w is not None else None


def _shown(name):
    """A mode's name for the log: this Python's own str."""
    return name if isinstance(name, str) else name.encode("utf-8")


def make_boards(mode_dir):
    """The mode boards scorefeed.cfg names (with the feed on, off or not set up), or None."""
    path = os.path.join(mode_dir, FEED_CFG)
    if not os.path.isfile(path):
        return None
    boards, title, port_name = [], "", ""
    for raw in _read(path).splitlines():
        ln = raw.strip()
        if ln.startswith("title "):
            title = ln[6:].strip()
        elif ln.startswith("port "):
            port_name = ln[5:].strip()
        elif ln.startswith("board "):
            try:
                if len(boards) >= BOARDS_MAX:
                    raise ValueError("a machine is on up to %d boards" % BOARDS_MAX)
                boards.append(board_line(ln[6:]))
            except ValueError as e:
                log("mode boards: a board line was left out - %s" % e)
        elif ln.startswith(("weekly ", "weekmode ")):
            word, _sp, rest = ln.partition(" ")
            try:
                (weekly_line if word == "weekly" else weekmode_line)(boards, rest)
            except ValueError as e:
                log("mode boards: a %s line was left out - %s" % (word, e))
    if not boards:
        return None
    for b in boards:
        if b.get("n"):
            continue                                    # PAD-2629: said when its week is known
        log('mode boards: runs of "%s" are posted to http://%s:%d as "%s"' % (
            _shown(b["mode"]), b["host"], b["port"], _shown(b["machine"])))
    _state["boards"] = Boards(boards, title or "Spooky game", port_name, os.path.join(
        os.path.dirname(LEVELS["path"] or settings_path(mode_dir)), WEEK_FILE))
    return _state["boards"]


def _closed_now(game, tr):
    """The switches closed now (the contacts, not active: an NC opto with a ball is open), as the board
    says; the ones the trace has seen when it cannot."""
    closed = set()
    try:
        states = _state["proc"].switch_get_states()
        for n, t in enumerate(states or ()):
            if n < 256:
                tr.state[n] = t in (1, 3)
                if t in (1, 3):
                    closed.add(n)
        return closed
    except Exception:
        return set(n for n, c in tr.state.items() if c)


def _all_scores(game):
    return [to_int(str(getattr(p, "score", 0)), 0) for p in _items(getattr(game, "players", None))[:4]]


# ============================================================================ the game's scoring
def _player_index(game):
    try:
        return int(getattr(game, "current_player_index", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _extra_balls(game):
    """The player up's extra balls (awarded, not yet played); -1 when there is no player."""
    try:
        p = game.current_player()
        return -1 if p is None else int(getattr(p, "extra_balls", 0) or 0)
    except Exception:
        return -1


def _save_ticks(bs):
    """PAD-2743: how many counts a second a procgame ball save's timer has: Rick and Morty's counts tenths (its
    timer_countdown asks for itself again after 0.1 s)."""
    try:
        f = getattr(bs, "timer_countdown", None)
        return 10 if 0.1 in getattr(f, "__func__", f).__code__.co_consts else 1
    except Exception:
        return 1


SAVE_MOST = 90            # s: a save counted in tenths is shown in two digits, and 100 s ends that game


def save_most(game, secs):
    return min(secs, SAVE_MOST) if _save_ticks(getattr(game, "ball_save", None)) == 10 else secs


def own_save_left(game):
    """PAD-2496: the seconds left of the ball save that runs now, 0 for none."""
    t = getattr(game, "trough", None)
    if _timed_trough(t):
        return max(0, int(getattr(t, "ball_save_time_remaining", 0) or 0))
    bs = getattr(game, "ball_save", None)
    try:
        if bs is None or not bs.is_active():
            return 0
        return max(0, int(bs.time_remaining() if hasattr(bs, "time_remaining") else
                          getattr(bs, "timer", 0) // _save_ticks(bs)))
    except Exception:
        return 0


def own_save_set(game, secs):
    """PAD-2496: the ball save that runs now, or none, to secs seconds."""
    t, bs = getattr(game, "trough", None), getattr(game, "ball_save", None)
    secs = save_most(game, secs)
    if _timed_trough(t):
        t.enable_ball_save(time=secs)
    elif secs <= 0:
        bs.disable()
        if getattr(bs, "mode_begin", 0):
            bs.mode_begin = 0
    elif isinstance(getattr(bs, "timer", None), (int, float)) and bs.timer > 0:     # procgame's: its countdown runs on
        bs.timer = secs * _save_ticks(bs)
        if getattr(bs, "mode_begin", 0):
            bs.timer_hold = bs.timer
    elif hasattr(bs, "set_time"):                                                  # The Big Lebowski's (padmodes_dp.py)
        bs.set_time(secs)
    elif hasattr(game, "enable_ball_saver"):
        game.enable_ball_saver(num_balls_to_save=1, time=secs, now=True, allow_multiple_saves=False)
    else:
        bs.start(1, secs, True, False)


def _timed_trough(t):
    """ApiLib's TroughController (PAD-2375): it serves, launches and times its own ball save.  procgame's Trough has an
    enable_ball_save too, but that one only sets a flag; its ball save is the game's enable_ball_saver."""
    return hasattr(t, "autolaunch") and hasattr(t, "serve")


def _balls_in_play(game):
    try:
        return int(game.trough.num_balls_in_play)
    except Exception:
        return -1


def _running_modes(game, ours=None):
    """The game's modes running now, by class name (the port report's game_modes).  Alice Cooper
    keeps some modes queued with modeStarted 0: those are not running."""
    out = []
    try:
        for md in list(game.modes):
            if md is ours or getattr(md, "modeStarted", 1) in (0, False):
                continue
            out.append(type(md).__name__)
    except Exception:
        pass
    return out


def pad_score(game):
    p = game.current_player()
    return p.score if p is not None else 0


def pad_award(game, points):
    if points > 0 and ability_of(_player_index(game)) == "double_points":      # PAD-2496
        points *= CH_POINTS
    before = pad_score(game)
    game.score(points)
    return pad_score(game) - before


# ============================================================================ the game's sounds
def _voice_channel():
    from procgame import sound as S
    from pygame import mixer
    return mixer.Channel(S.CH_VOICE)


def _voice_busy():
    try:
        return bool(_voice_channel().get_busy())
    except Exception:
        return False


def _voice_now():
    try:
        ch = _voice_channel()
        return ch.get_sound() if ch.get_busy() else None
    except Exception:
        return None


# ============================================================================ the panel
def colour(hexs, default=(255, 255, 255, 255)):
    h = (hexs or "").strip().lstrip("#")
    if len(h) not in (6, 8):
        return default
    try:
        v = [int(h[i:i + 2], 16) for i in range(0, len(h), 2)]
    except ValueError:
        return default
    return tuple(v + [255] * (4 - len(v)))


def commas(n):
    if isinstance(n, str):           # PAD-2130: the settings page's values are text
        return n
    return "{:,}".format(int(n))


def _hd(f):
    """An HD (TrueType) font of the game's: the panel sizes its rows with it. American Pinball's older procgame keeps
    bitmap DMD fonts beside them (Houdini's "default" is one), which have no name to size by."""
    return f is not None and hasattr(f, "name") and hasattr(f, "draw")


def _fonts(game):
    av = AV.on(game)
    return av.fonts if av is not None else getattr(game, "fonts", {}) or {}


def _sound(game):
    """The game's sound controller; on an apiav title padapiav.Sound over it, which has the same names."""
    av = AV.on(game)
    return av.sound if av is not None else game.sound


def _font(game, name):
    fonts = _fonts(game)
    for k in (name, "default"):
        if _hd(fonts.get(k)):
            return fonts[k]
    hd = [k for k in sorted(fonts) if _hd(fonts[k])]
    return fonts[hd[0]] if hd else None


def _fit(font, text, width, size, height=0):
    """The biggest size up to *size* at which *text* fits *width* (and *height*, when given) in *font*."""
    if hasattr(font, "pad_size"):                 # PAD-2375: an apiav title's
        measure = font.pad_size
    else:
        from procgame.dmd.sdl2_displaymanager import sdl2_DisplayManager
        dm = sdl2_DisplayManager.inst()

        def measure(text, size):
            return dm.font_get_size(text, font.name, size)
    while size > 10:
        tw, th = measure(text, size)[:2]
        if tw <= width and (not height or th <= height):
            break
        size -= 2
    return size, measure(text, size)


def blocks_rows(m, secs, scr):
    """The panel's rows: (key, text, colour), the title, its value and its time, then a blocks mode's text lines."""
    on, prog, lines = scr if scr is not None else (True, None, {})
    rows = []
    if on:
        rows = [("title", m["title"], "ffffff"), ("value", commas(m["total"] if prog is None else prog), "ffdc00"),
                ("timer", m.get("hint") or ("" if secs < 0 else str(secs)), "ffffff")]
    for k in sorted(lines):
        text, rgb = lines[k]
        rows.append(("line%d" % k, text, "%06x" % (rgb & 0xffffff)))
    return rows


# PAD-2467: a turn's name: small "PLAYER 2" over the name, on a solid box so the game's own words do not show through
NAME_PANEL = {"title_color": "ffb000", "value_color": "ffffff", "panel_color": "000000",
              "panel_at": "22 36 56 27", "title_at": "4 9 92 22", "value_at": "4 36 92 54"}


def panel_layer(game, m, secs, scr=None):
    """The mode's panel: a box over the game's screen with its title, its total and its time
    left, each row in the game's own HD fonts, shrunk to its row; a blocks mode's text lines
    (PAD-2039) go under them, and its panel may be hidden to leave only those lines."""
    dmd = AV.dmd_of(game)
    cfg = m["cfg"]
    W, H = _display_size(game)
    on = scr is None or scr[0]
    extra = [r for r in blocks_rows(m, secs, scr) if r[0].startswith("line")]
    if not on and not extra:
        return None
    at = place(cfg, "panel_at")                   # PAD-2367: the panel's own box, in place of the panel word's
    x0, y0, w, h0 = ([int(a * b / 100.0) for a, b in zip(at, (W, H, W, H))] if at else
                     [int(W * 0.22), int(H * PLACES.get(cfg.get("panel", "middle"), 0.36)), int(W * 0.56), int(H * 0.27)])
    w, h0 = max(8, w), max(8, h0) if on else 0
    lh = int(H * 0.075)
    h = h0 + lh * len(extra)
    top = 0                                       # the panel's first row: under a blocks mode's lines when it stands low
    if at and extra and y0 + h > H and y0 >= h - h0:
        top = h - h0
    frame = dmd.Frame(w, h)
    frame.fill_rect(0, 0, w, h, colour(cfg.get("panel_color"), (0, 0, 0, 176)))
    rows = []
    if on:
        rows = [("title", m["title"], 0.0, 0.45, "ffffff"),
                ("value", commas(m["total"] if scr is None or scr[1] is None else scr[1]), 0.42, 0.36, "ffdc00"),
                ("timer", m.get("hint") or ("" if secs < 0 else str(secs)), 0.76, 0.24, "ffffff")]
    for k, text, ry, frac, col in rows:
        if not text:
            continue
        f = _font(game, cfg.get("font_" + k, ""))
        if f is None:
            continue
        c = colour(cfg.get(k + "_color"), colour(col))
        own = place(cfg, k + "_at")               # PAD-2367: this text's own box, in percent of the panel
        if own:
            bx, by, bw, bh = w * own[0] / 100.0, h0 * own[1] / 100.0, w * own[2] / 100.0, h0 * own[3] / 100.0
            size, (tw, th) = _fit(f, text, int(bw), max(10, int(bh)), max(1, int(bh)))
            f.draw(frame, text, int(bx + (bw - tw) / 2), int(top + by + (bh - th) / 2), c[:3], None, font_size=size)
            continue
        size, (tw, th) = _fit(f, text, int(w * 0.92), int(h0 * frac * 0.78))
        f.draw(frame, text, int((w - tw) / 2), int(top + h0 * ry + (h0 * frac - th) / 2), c[:3], None, font_size=size)
    for i, (k, text, col) in enumerate(extra):
        f = _font(game, cfg.get("font_value", ""))
        if f is None or not text:
            continue
        size, (tw, th) = _fit(f, text, int(w * 0.92), int(lh * 0.78))
        f.draw(frame, text, int((w - tw) / 2), int((0 if top else h0) + lh * i + (lh - th) / 2), colour(col)[:3], None, font_size=size)
    layer = dmd.FrameLayer(opaque=False, frame=frame)
    layer.set_target_position(x0, y0 - top)
    return layer


# PAD-2369: a blocks mode's gauge and menu, as boxes both displays draw (padmodes_dp.py has its own boxes_layer): a
# list a layer, its first item the box it covers; (x, y, w, h, colour, text or None), in percent of the screen
def over_boxes(menu, gauge, height):
    out = []
    if gauge is not None:
        m, pips, rgb, lit = gauge
        y = 3 if m["cfg"].get("panel", "middle") == "bottom" else 90
        step = 40.0 / pips
        row = [(29, y, 42, 7, (0, 0, 0, 200), None)]
        for i in range(pips):
            c = rgb if i < lit else 0x383838
            row.append((30 + step * i + step * 0.08, y + 1.5, step * 0.84, 4, (c >> 16 & 255, c >> 8 & 255, c & 255, 255), None))
        out.append(row)
    if menu is not None:
        title, items, rgb, secs = menu
        if height < 200 and len(items) > 4:          # Dutch Pinball's colour DMD: four lines of it can be read
            at = [on for _t, on in items].index(True)
            top = max(0, min(at - 2, len(items) - 4))
            items = items[top:top + 4]
        lh = 11.0 if height >= 200 else 18.0
        h = lh * (len(items) + 1) + 4
        y = max(0.0, (100 - h) / 2)
        c = (rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255)
        x, w = (8, 84) if height < 200 and len(title) > 24 else (20, 60)     # PAD-2496: a character's line on that DMD
        box = [(x, y, w, h, (0, 0, 0, 235), None), (x + 2, y + 2, w - 12, lh, (255, 255, 255, 255), title),
               (x + w - 10, y + 2, 8, lh, c + (255,), "%d" % secs)]
        for i, (text, on) in enumerate(items):
            top = y + 2 + lh * (i + 1)
            if on:
                box.append((22, top + lh * 0.05, 56, lh * 0.9, tuple(v // 3 for v in c) + (255,), None))
            box.append((24, top, 52, lh, (c if on else (170, 170, 170)) + (255,), text))
        out.append(box)
    return out


def boxes_layer(game, boxes):
    dmd = AV.dmd_of(game)
    W, H = _display_size(game)
    x0, y0, w0, h0 = [int(v) for v in (boxes[0][0] * W / 100.0, boxes[0][1] * H / 100.0, boxes[0][2] * W / 100.0,
                                       boxes[0][3] * H / 100.0)]
    frame = dmd.Frame(max(8, w0), max(8, h0))
    for x, y, w, h, c, text in boxes:
        x, y, w, h = int(x * W / 100.0) - x0, int(y * H / 100.0) - y0, max(1, int(w * W / 100.0)), max(1, int(h * H / 100.0))
        if text is None:
            frame.fill_rect(x, y, w, h, c)
            continue
        f = _font(game, "")
        if f is None or not text:
            continue
        size, (tw, th) = _fit(f, text, int(w * 0.96), int(h * 0.72))
        f.draw(frame, text, int(x + (w - tw) / 2), int(y + (h - th) / 2), c[:3], None, font_size=size)
    layer = dmd.FrameLayer(opaque=False, frame=frame)
    layer.set_target_position(x0, y0)
    return layer


# ============================================================================ the port report
def _asset_list(game):
    """config/asset_list.yaml (the game's own list of its sounds and fonts), or {}."""
    try:
        import yaml
        base = os.path.join(os.path.dirname(_HERE), "config")
        with open(os.path.join(base, "asset_list.yaml")) as f:
            out = yaml.safe_load(f) or {}
        for name in out.get("AssetListFiles") or ():         # PAD-2375: Oktoberfest splits its list by mode
            with open(os.path.join(base, os.path.basename(str(name)))) as f:
                more = yaml.safe_load(f) or {}
            for group in ("Audio", "Fonts"):
                for kind, rows in (more.get(group) or {}).items():
                    if isinstance(rows, list):
                        at = out.get(group) or {}
                        at[kind] = (at.get(kind) or []) + rows
                        out[group] = at
        return out
    except Exception:
        log("asset_list.yaml not read: %s" % traceback.format_exc().splitlines()[-1])
        return {}


def _is_voice(snd, entry):
    """A sound of the game's is a voice line: Spooky's procgame keeps a dict per key (is_voice); American Pinball's
    older one a list of Sound objects, each with its sound_type (PAD-2155)."""
    if isinstance(entry, dict):
        return bool(entry.get("is_voice"))
    mod = sys.modules.get(type(snd).__module__) if snd is not None else None
    tv = getattr(mod, "TYPE_VOICE", None)
    try:
        return tv is not None and any(getattr(x, "sound_type", None) == tv for x in entry)
    except TypeError:
        return False


def _machine_switches(game):
    """{name: label} from the machine yaml the game loaded (PRSwitches)."""
    cfg = getattr(game, "config", None) or {}
    out = {}
    try:
        for name, v in (cfg.get("PRSwitches") or {}).items():
            out[name] = (v or {}).get("label") or name
    except Exception:
        pass
    return out


def _switch_order(sw):
    n = getattr(sw, "number", None)
    return (0, n, sw.name) if isinstance(n, int) else (1, 0, sw.name)


def _display_size(game):
    """(width, height) of the game's screen: SkeletonGame's display_width/height, else (American Pinball's older
    procgame) config.yaml's dmd_dots_w/h, else 1280x720."""
    av = AV.on(game)
    if av is not None:
        return av.defs.size
    w, h = getattr(game, "display_width", 0), getattr(game, "display_height", 0)
    if not (w and h):
        try:
            from procgame import config
            w = w or config.value_for_key_path("dmd_dots_w", 0)
            h = h or config.value_for_key_path("dmd_dots_h", 0)
        except Exception:
            pass
    return int(w or 1280), int(h or 720)


# ---------------------------------------------------------------- what a .stock file can change (PAD-2494)
#: the libraries under the game's own modules: their classes are no game's modes
STOCK_FRAMEWORK = ("procgame", "ApiLib", "dp", "pinproc")


def _attr_loads(code):
    """[(owner, name)] of every attribute *code* reads, nested functions too: ("game", "score") for self.game.score,
    (None, "score") when the owner is a call's result or an item."""
    out, prev = [], None
    if sys.version_info[0] < 3:                          # a frozen game may ship no dis: 2.7's own opcode numbers
        co, i, ext = bytearray(code.co_code), 0, 0
        while i < len(co):
            op, arg = co[i], None
            i += 1
            if op >= 90:
                arg = co[i] | co[i + 1] << 8 | ext
                i += 2
            if op == 145:                                # EXTENDED_ARG
                ext = arg << 16
                continue
            ext = 0
            if op == 106:                                # LOAD_ATTR
                out.append((prev, code.co_names[arg]))
                prev = code.co_names[arg]
            elif op == 124:                              # LOAD_FAST
                prev = code.co_varnames[arg]
            elif op in (101, 116):                       # LOAD_NAME, LOAD_GLOBAL
                prev = code.co_names[arg]
            elif op == 136:                              # LOAD_DEREF
                prev = (code.co_cellvars + code.co_freevars)[arg]
            else:
                prev = None
    else:
        import dis
        for ins in dis.get_instructions(code):
            v = ins.argval[-1] if isinstance(ins.argval, tuple) and ins.argval else ins.argval
            v = v if isinstance(v, str) else None
            if ins.opname in ("LOAD_ATTR", "LOAD_METHOD"):
                out.append((prev, v))
                prev = v
            elif ins.opname.startswith(("LOAD_FAST", "LOAD_GLOBAL", "LOAD_NAME", "LOAD_DEREF")):
                prev = v
            elif ins.opname not in ("CACHE", "EXTENDED_ARG", "NOP"):
                prev = None
    for c in code.co_consts:
        if hasattr(c, "co_code"):
            out.extend(_attr_loads(c))
    return out


def _codes(cls):
    """[(name, code)] of the functions *cls* itself defines."""
    out = []
    for n, v in list(vars(cls).items()):
        if isinstance(v, (staticmethod, classmethod)):
            v = v.__get__(None, cls)
        elif isinstance(v, property):
            v = v.fget
        v = getattr(v, "__func__", v) if isinstance(v, _types.MethodType) else v
        if isinstance(v, _types.FunctionType):            # nothing else: a game's own object may raise at any getattr
            out.append((n, v.__code__))
    return out


def _consts(code):
    out = set()
    for c in code.co_consts:
        if hasattr(c, "co_code"):
            out |= _consts(c)
        elif isinstance(c, tuple):
            out |= set(x for x in c if isinstance(x, str))
        elif isinstance(c, str):
            out.add(c)
    return out


def _framework(cls):
    return (getattr(cls, "__module__", "") or "").split(".")[0] in STOCK_FRAMEWORK


def stock_scan(live, base, game_cls, switches, owners=("game",)):
    """{mode class: {"scores": True or False, "switches": [names]}} for the modes *live* (instances): what install_stock
    can change on each.  A mode scores when its own code calls the game's score, or a method of the game or of a
    library class of its own that does (the award is the mode's either way: _award_mode).  Its switches are the ones
    it has handlers for now, and the ones its code names where it adds handlers."""
    def scoring(classes, start):
        """The methods of *classes* that reach the score call through each other."""
        names, codes = set(start), [c for k in classes if k is not object for c in _codes(k)]
        while True:
            more = set(n for n, c in codes if n not in names and any(
                a in names and o == "self" or a == "score" and o in owners for o, a in _attr_loads(c)))
            if not more:
                return names
            names |= more

    by_game = scoring(game_cls.__mro__, ("score",))
    out = {}
    for m in live:
        cls = type(m)
        own = [k for k in cls.__mro__ if k is not object and k is not base and not _framework(k)]
        lib = [k for k in cls.__mro__ if k is not object and _framework(k)]
        by_lib = scoring(lib, ("score",) if callable(getattr(cls, "score", None)) else ())
        scores, sws = False, set()
        for k in own:
            for _n, code in _codes(k):
                loads = _attr_loads(code)
                scores = scores or any(
                    o in owners and a in by_game and (o != "instance" or a == "score") or o == "self" and a in by_lib
                    for o, a in loads)          # "instance": a singleton (dp's Main.instance), any class can have one
                if any(a == "add_switch_handler" for _o, a in loads):
                    sws |= _consts(code) & set(switches)
        for h in getattr(m, "_Mode__accepted_switches", None) or ():
            n = h.get("name") if isinstance(h, dict) else getattr(h, "name", None)
            if n is None and isinstance(h, (tuple, list)) and h:
                n = h[0]
            if n in switches:
                sws.add(n)
        e = out.setdefault(cls.__name__, {"scores": False, "switches": []})
        e["scores"] = e["scores"] or scores
        e["switches"] = sorted(set(e["switches"]) | sws)
    return out


def port_report(game):
    labels = _machine_switches(game)
    sws = sorted(_items(game.switches), key=_switch_order)
    sw = [s.name for s in sws]
    lamps = []
    for group in ("leds", "lamps"):
        for it in _items(getattr(game, group, None) or []):
            if it.name not in lamps:
                lamps.append(it.name)
    assets = _asset_list(game) if AV.on(game) is None else {}
    audio = assets.get("Audio") or {}
    paths = {}
    for kind in ("Voice", "Effects", "Music"):
        for e in audio.get(kind) or ():
            if isinstance(e, dict) and e.get("key") and e.get("file"):
                paths.setdefault(e["key"], "%s/%s" % (kind.lower(), e["file"]))
    av = AV.on(game)
    snd = _sound(game) if av is not None else getattr(game, "sound", None)
    sounds = getattr(snd, "sounds", {}) or {}
    # Oktoberfest and Valhalla each keep one sound under None or "": no mode can name it
    voice = sorted(k for k, v in sounds.items() if k and _is_voice(snd, v))
    effects = sorted(k for k, v in sounds.items() if k and not _is_voice(snd, v))
    fonts = sorted(k for k, f in _fonts(game).items() if k and _hd(f))
    font_files = {}
    hd = (assets.get("Fonts") or {}).get("HDFonts") or ()
    for e in hd:
        if isinstance(e, dict) and e.get("key") in fonts:
            font_files[e["key"]] = [e.get("file"), e.get("size")]
    if av is not None:                              # a font file a name; no size, a mode takes it at any
        fonts = av.defs.font_names
        font_files = dict((k, [os.path.basename(av.fonts[k].path), None]) for k in fonts)
        paths = av.defs.sound_paths()
    modes, types, live = [], {}, []
    for t, lst in sorted((getattr(game, "known_modes", {}) or {}).items()):
        for ref in lst:
            m = ref()
            if m is not None and type(m).__name__ != "PadRuntime":
                live.append(m)
                modes.append(type(m).__name__)
                types[type(m).__name__] = [int(t), int(m.priority)]
    return {
        "engine": "proc", "runtime": VERSION, "game_class": type(game).__name__,
        "display": ([UNITY_W, UNITY_H] if unity_client(game) is not None else
                    list(_display_size(game))),
        "screen": "unity_player" if unity_client(game) is not None else
                  "apiav" if av is not None else "skeletongame",
        "switches": sw, "switch_ids": dict((s.name, getattr(s, "number", "")) for s in sws),
        "switch_labels": dict((s.name, labels.get(s.name, s.name)) for s in sws),
        "lamps": lamps, "sounds": voice + effects, "voice_lines": len(voice), "sound_paths": paths,
        "music": sorted(k for k in (getattr(snd, "music", None) or {}) if k),
        "game_modes": modes, "game_mode_types": types, "fonts": fonts, "font_files": font_files,
        "stock_scan": stock_scan(live, _mode_base(), type(game), sw),
        "coils": sorted(c.name for c in _items(getattr(game, "coils", None) or [])),
    }


# ============================================================================ Alice Cooper's screen
# Alice Cooper's Nightmare Castle (PAD-1421) draws nothing with SkeletonGame layers: its screen is a
# Unity player the game drives over TCP (game.tcpclient: ``||{'cmd':'APPEND_TEXT',...}`` messages to
# 127.0.0.1:9999).  Its panel is the game's own kind of text: rows on the player's 684x384 virtual
# screen (x 342 is the middle), each with a black copy 3 dots down-right one step behind it, as the
# game's hurry-up timer and high scores are drawn.  The player has one font and no boxes, so a mode
# on Alice Cooper takes no font_* and no panel_color (the check refuses them by name).
#
# The game clears what is on its screen as its own modes come and go (tcpclient.unload_assets at
# every mode start), so the rows are sent again once a second while a mode is shown.
UNITY_W, UNITY_H = 684, 384
UNITY_LAYER = "quick_layer"      # above base_layer (the room) and vid_layer (the game's mode videos)
UNITY_DEPTH = -300               # in front of the game's own quick_layer texts (-110 .. -290)
#: (row, size, dy from the place's y) - sizes in the player's text units (the hurry-up timer is 20)
UNITY_ROWS = (("title", 10, 0), ("value", 8, 34), ("timer", 7, 62))
UNITY_PLACES = {"top": 92, "middle": 160, "bottom": 262}
UNITY_REFRESH = 1.0
#: PAD-2367: the player's font, per text size unit in screen units (measured on its screen at sizes 5 and 10): a capital's
#: height, the widest average letter, and how far the middle of the letters is above the y a text is sent with
UNITY_LINE, UNITY_CHAR, UNITY_RISE = 3.0, 2.9, 0.3
#: the three texts in percent of a placed panel, when the mode gives them no box of their own
PANEL_ROWS = {"title": (4, 0, 92, 40), "value": (4, 40, 92, 34), "timer": (4, 74, 92, 26)}


def unity_places(cfg):
    """PAD-2367: {panel, title, value, timer: x y w h in the player's units} when a mode places any of them, else None."""
    if not any(place(cfg, k) for k in ("panel_at", "title_at", "value_at", "timer_at")):
        return None
    at = place(cfg, "panel_at")
    if at:
        x, y, w, h = [int(a * b / 100.0) for a, b in zip(at, (UNITY_W, UNITY_H, UNITY_W, UNITY_H))]
    else:
        x, w, h = int(UNITY_W * 0.22), int(UNITY_W * 0.56), 90
        y = UNITY_PLACES.get(cfg.get("panel", "middle"), UNITY_PLACES["middle"])
    out = {"panel": (x, y, w, h)}
    for k in PANEL_ROWS:
        b = place(cfg, k + "_at") or PANEL_ROWS[k]
        out[k] = (x + int(w * b[0] / 100.0), y + int(h * b[1] / 100.0), max(1, int(w * b[2] / 100.0)), max(1, int(h * b[3] / 100.0)))
    return out


def unity_fit(text, w, h):
    """The text size (whole units, 3 at least) that fills a box *h* high without passing its width."""
    return max(3, int(min(h / UNITY_LINE, w / (UNITY_CHAR * max(1, len(text))))))


def unity_client(game):
    """The game's Unity player client (Alice Cooper), or None for a game drawing its own layers."""
    tcp = getattr(game, "tcpclient", None)
    return tcp if tcp is not None and hasattr(tcp, "append_text") else None


def unity_names():
    out = []
    for k in [k for k, _s, _y in UNITY_ROWS] + ["line%d" % i for i in range(8)]:
        out += ["pad_" + k, "pad_" + k + "_b"]
    return out


def unity_clear(tcp):
    for n in unity_names():
        tcp.remove_text(n)


def unity_panel(tcp, m, secs, scr=None):
    """Send the mode's panel to the Unity player: its rows, each with its shadow, then a blocks
    mode's text lines (PAD-2039)."""
    cfg = m["cfg"]
    y0 = UNITY_PLACES.get(cfg.get("panel", "middle"), UNITY_PLACES["middle"])
    own = unity_places(cfg)                              # PAD-2367
    got = blocks_rows(m, secs, scr)
    rows = dict((k, (t, c)) for k, t, c in got)
    places = [r + (UNITY_W // 2,) for r in UNITY_ROWS if r[0] in rows]
    lines = [k for k, _t, _c in got if k.startswith("line")]
    below, mid = (UNITY_ROWS[-1][2] + 24) if places else 0, UNITY_W // 2
    if own:                                              # each text sized to its box, centred in it
        x, y0, w, h = own["panel"]
        below, mid = h + 6 if places else 0, x + w // 2
        if y0 + below + 20 * len(lines) > UNITY_H:       # no room under it: over it
            below = -6 - 20 * len(lines)
        for i, r in enumerate(places):
            bx, by, bw, bh = own[r[0]]
            size = unity_fit(rows[r[0]][0], bw, bh)
            places[i] = (r[0], size, by + bh // 2 + int(round(size * UNITY_RISE)) - y0, bx + bw // 2)
    places += [(k, 6, below + 20 * i, mid) for i, k in enumerate(lines)]
    unity_clear(tcp)
    for k, size, dy, mx in places:
        text, col = rows[k]
        if not text:
            continue
        text = text.replace("'", "").replace("\\", "")       # the message is a quoted dict
        r, g, b = [c / 255.0 for c in colour(cfg.get(k + "_color"), colour(col))[:3]]
        y = y0 + dy
        tcp.append_text("pad_" + k + "_b", mx + 3, y + 3, UNITY_DEPTH + 1, text, size,
                        0, 0, 0, justify="center", layer=UNITY_LAYER)
        tcp.append_text("pad_" + k, mx, y, UNITY_DEPTH, text, size, r, g, b,
                        justify="center", layer=UNITY_LAYER)
