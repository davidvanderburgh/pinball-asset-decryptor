"""padvideo_proc.py - a video mode played inside a Spooky P-ROC (SkeletonGame) game (PAD-1675, epic PAD-1654).

Python 2.7 (the machine's), read by Python 3 for the tests. A mode file with ``video_mode = <slug>`` plays the video
mode the app built beside it (plugins/spooky/video_modes.py): ``<slug>.vmcfg``, ``<slug>.vmpack``, the raw premultiplied
picture sheets, WAVs and mp4 clips, and ``../libpadvm.so`` (core/video_mode/engine/vm_host.c: the engine and its drawing
backend, loaded with ctypes).

A play: the ball stays where it went in (the coil gate: every coil call of the game's - pulse, patter, schedule, enable -
is held back while we play, the last one per coil kept), the flippers go off (``game.enable_flippers(False)``), the ball
search waits. The engine steps 60 times a second of wall time in the runtime's mode_tick (at most 4 a tick), reading the
flipper buttons and the third button as held levels (``game.switches.<name>.is_active()``); libpadvm draws the newest
list on a thread of its own and each finished frame goes into an SDL streaming texture that is the frame of our mode's
layer, the stage fitted to the game's display at one scale, centred. Sounds through the game's sound controller, a clip
through SkeletonGame's MovieLayer (no file: 2 s). Won or lost it pays through the game's score and the mode ends; every
end from outside (the ball's end, a tilt, the game's end) does the same clean-up: the gate open, the ball kicked out by
the coil the game asked for most while it held, the flippers back (not after a tilt), our layer gone. The last line of a
play is vmrun's END line.

Proofs: <slug>.replay (``seed N level N offset N``), <slug>.inputs (one byte a step) and <slug>.holds (step numbers) in
the mode folder replay a recording instead of the buttons, held at each listed step until <slug>.go names it.

PAD-2492: Dutch Pinball's and American Pinball's games play it too. DpPlay draws on The Big Lebowski's full-resolution
layer (its dots are 272 x 102, the screen behind them is not) and plays its clips as the game's own .cdmd. ApiavPlay is for
the American Pinball games whose screen is a program of its own (apiav): the engine and the drawing run there
(tools/padvm/padvm_pbio.c preloaded into it), the ball, the buttons, the sounds and the score stay here.
"""
import ctypes
import mmap
import os
import struct
import time
import traceback

IN_LEFT, IN_RIGHT, IN_ACTION, IN_CLIP_DONE = 1, 2, 4, 8
EV_CLIP_START, EV_CLIP_STOP, EV_PHASE_START, EV_PHASE_WON, EV_PHASE_LOST, EV_FINISHED = 1, 2, 3, 4, 5, 12
STRAIGHT = 2
TOTAL_MS = 3000                    # PAD-1849: the last frame and its total stay this long
TOTAL_FADE_MS = 250                # the band fades in over this
GATED = ("pulse", "future_pulse", "patter", "pulsed_patter", "schedule", "enable")
#: drivers that only light something (SkeletonGame keeps flashers and lamp strings among its coils): never held back,
#: never the kick
LIGHT_WORDS = ("light", "flash", "lamp", "led", "gi", "spot")


def read_files(d, slug):
    """{...} the built video mode as the runtime plays it, or {"err": why}."""
    cfg, pack = os.path.join(d, slug + ".vmcfg"), os.path.join(d, slug + ".vmpack")
    if not os.path.isfile(cfg) or not os.path.isfile(pack):
        return {"slug": slug, "err": "no %s.vmcfg / .vmpack in the mode folder (build it in the app)" % slug}
    with open(pack, "rb") as f:
        data = f.read()
    v = {"slug": slug, "err": None, "pack": data, "seed": 1, "title": slug, "buttons": ["", "", ""],
         "pay": (1, 0, 0), "pics": [], "sounds": {}, "clips": {}}
    with open(cfg) as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            w = line.split()
            if w[0] == "title":
                v["title"] = line[5:].strip()
            elif w[0] == "seed" and len(w) > 1:
                v["seed"] = int(w[1])
            elif w[0] == "buttons":
                v["buttons"] = [x if x != "-" else "" for x in (w[1:] + ["", "", ""])[:3]]
            elif w[0] == "pay" and len(w) > 3:
                v["pay"] = (max(1, int(w[1])), int(w[2]), int(w[3]))
            elif w[0] == "pic" and len(w) >= 5:
                v["pics"].append((int(w[1]), w[2], int(w[3]), int(w[4]), len(w) > 5 and w[5] == "nearest"))
            elif w[0] == "sound" and len(w) >= 4:
                v["sounds"][int(w[1])] = (w[2], w[3])
            elif w[0] == "clip" and len(w) >= 3:
                v["clips"][int(w[1])] = w[2]
    return v


_LIB = [None, ""]


def library(pad_dir):
    """libpadvm through ctypes (once), or None (and why in _LIB[1])."""
    if _LIB[0] is not None:
        return _LIB[0]
    p = os.path.join(pad_dir, "libpadvm.so")
    try:
        L = ctypes.CDLL(p)
        L.pvm_take.restype = ctypes.POINTER(ctypes.c_uint8)
        L.pvm_hash.restype = ctypes.c_uint64
        L.pvm_draw_ms.restype = ctypes.c_double
        L.pvm_step_no.restype = ctypes.c_uint32
        L.pvm_atlas_file.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        if hasattr(L, "pvm_total"):    # PAD-1849: an older card's libpadvm has no total
            L.pvm_total.argtypes = [ctypes.c_int32, ctypes.c_longlong, ctypes.c_int32]
        _LIB[0] = L
    except OSError as e:
        _LIB[1] = "%s: %s" % (p, e)
    return _LIB[0]


#: one clip step decodes at most this many frames: a slow machine shows the clip slower, never the game
CLIP_CATCH_UP = 4


def own_movie(dmd, path, repeat=False, opaque=False):
    """A MovieLayer for procgame.dmd that reads the file itself.  The game's own plays every movie through one child
    process (Rick and Morty's NXPVideoController); a clip of ours opened as the game opens one of its own (TILT) kills
    that child and the game waits on it for good (PAD-2492).  Raises where the game has no OpenCV or no SDL2 screen."""
    import cv2
    import sdl2
    import sdl2.ext
    from procgame.dmd.sdl2_displaymanager import sdl2_DisplayManager
    prop = lambda new, old: getattr(cv2, new) if hasattr(cv2, new) else getattr(cv2.cv, old)
    cap = cv2.VideoCapture(path)
    w = int(cap.get(prop("CAP_PROP_FRAME_WIDTH", "CV_CAP_PROP_FRAME_WIDTH")))
    h = int(cap.get(prop("CAP_PROP_FRAME_HEIGHT", "CV_CAP_PROP_FRAME_HEIGHT")))
    rate = float(cap.get(prop("CAP_PROP_FPS", "CV_CAP_PROP_FPS")) or 0)
    count = int(cap.get(prop("CAP_PROP_FRAME_COUNT", "CV_CAP_PROP_FRAME_COUNT")) or 0)
    if not cap.isOpened() or w < 1 or h < 1:
        raise IOError("%s does not open" % os.path.basename(path))
    if not 1.0 <= rate <= 240.0:
        rate = 30.0
    dm = sdl2_DisplayManager.inst()
    tr = getattr(dm, "texture_renderer", None)
    ren = getattr(tr, "sdlrenderer", None) or getattr(tr, "renderer", None) or tr
    tex = sdl2.SDL_CreateTexture(ren, sdl2.SDL_PIXELFORMAT_BGR24, sdl2.SDL_TEXTUREACCESS_STREAMING, w, h)
    if not tex:
        raise RuntimeError("SDL_CreateTexture: %s" % sdl2.SDL_GetError())

    class OwnMovie(dmd.Layer):
        def __init__(self):
            dmd.Layer.__init__(self, opaque)
            self.cap, self.width, self.height, self.fps = cap, w, h, rate
            self.hold, self.repeat, self.frame_count = True, repeat, count
            self.duration = count / rate
            self.frame_pointer, self.since, self.listeners, self.over = 0, None, [], False
            self.frame = dmd.Frame(w, h)
            self.frame.pySurface = sdl2.ext.TextureSprite(tex.contents if hasattr(tex, "contents") else tex)

        def get_width(self):
            return self.width

        def get_height(self):
            return self.height

        def add_frame_listener(self, _index, fn, *_args):
            """Only the end is told (-1)."""
            self.listeners.append(fn)

        def reset(self):
            """The game resets a layer it takes off and on: a clip goes on where it is."""

        def ended(self):
            if self.repeat and self.frame_pointer:      # read again from its first frame
                self.cap.release()
                self.cap = cv2.VideoCapture(path)
                self.frame_pointer, self.since = 0, time.time()
                return
            self.over, self.frame_count = True, max(1, self.frame_pointer)
            self.cap.release()
            for fn in self.listeners:
                fn()

        def next_frame(self):
            now = time.time()
            if self.since is None:
                self.since = now
            if not self.over:
                behind = int((now - self.since) * self.fps) + 1 - self.frame_pointer
                if behind > CLIP_CATCH_UP:
                    self.since += (behind - CLIP_CATCH_UP) / self.fps
                    behind = CLIP_CATCH_UP
                got = False
                for _ in range(behind):
                    if not self.cap.grab():
                        self.ended()
                        break
                    got = True
                    self.frame_pointer += 1
                if got and not self.over and self.frame_pointer:
                    ok, px = self.cap.retrieve()
                    if ok:
                        sdl2.SDL_UpdateTexture(tex, None, px.ctypes.data_as(ctypes.c_void_p), int(px.strides[0]))
            return self.frame
    return OwnMovie()


def movie(dmd, path, repeat=False, opaque=False, log=None):
    """A clip of ours on *dmd*'s screen: our own reader on a game with the real procgame.dmd, else the stand-in's
    (padapiav.py and padmodes_dp.py have fit_layer) or the game's MovieLayer."""
    if not hasattr(dmd, "fit_layer"):
        try:
            return own_movie(dmd, path, repeat, opaque)
        except Exception:
            if log is not None:
                log("clip %s: the game's own player shows it (%s)" % (
                    os.path.basename(path), traceback.format_exc().strip().splitlines()[-1]))
    return dmd.MovieLayer(opaque=opaque, hold=True, repeat=repeat, movie_file_path=path)


class Gate(object):
    """The game's coil calls held back while a play holds the ball: each driver class's pulse, patter, schedule and
    enable replaced by one that keeps the call (the last per coil) and drops it; disable still goes."""

    NAMES = GATED

    def __init__(self, game, log, holder=""):
        self.game, self.log = game, log
        self.holder = (holder or "").lower()
        self.on = False
        self.count, self.last = {}, {}
        self.patched = []

    def _classes(self):
        out = []
        coils = getattr(self.game, "coils", None)
        try:
            items = list(coils) if coils is not None else []
        except Exception:
            items = []
        for c in items:
            k = type(c)
            if k not in out:
                out.append(k)
        return out

    def passes(self, n):
        """This coil's calls are never held back."""
        return any(w in n.lower() for w in LIGHT_WORDS)

    def kept(self, n):
        """A call to coil n was held back."""

    def open(self):
        gate = self
        for k in self._classes():
            for name in self.NAMES:
                orig = k.__dict__.get(name) or getattr(k, name, None)
                if orig is None or getattr(orig, "_pad_gated", False):
                    continue

                def make(orig, name):
                    def gated(drv, *a, **kw):
                        n = getattr(drv, "name", "?")
                        if name == "disable":           # hold_ball (PAD-2367): off is off, nothing is left to send
                            gate.last.pop(n, None)
                            return orig(drv, *a, **kw)
                        if not gate.on or gate.passes(n):
                            return orig(drv, *a, **kw)
                        gate.count[n] = gate.count.get(n, 0) + 1
                        gate.last[n] = (orig, drv, a, kw, name)
                        gate.kept(n)
                        return None
                    gated._pad_gated = True
                    return gated
                had = name in k.__dict__
                setattr(k, name, make(orig, name))
                self.patched.append((k, name, orig if had else None))
        self.count, self.last = {}, {}
        self.on = True
        self.log("coil gate ON: the game's coil calls are held back (%d driver class(es))" % len(self._classes()))

    def close(self):
        self.on = False
        for k, name, orig in reversed(self.patched):
            try:
                if orig is None:
                    delattr(k, name)
                else:
                    setattr(k, name, orig)
            except Exception:
                pass
        self.patched = []

    def most(self):
        return sorted(self.count.items(), key=lambda kv: -kv[1])

    def holder_coil(self):
        """The coil to kick the ball out with: one named after the holder that started the play (scoop -> scoopEject),
        else the one the game asked to fire most while it held."""
        stem = self.holder.rstrip("0123456789_").replace("_", "")
        named = [n for n, _c in self.most() if stem and stem in n.lower().replace("_", "")]
        if named:
            return named[0]
        m = self.most()
        return m[0][0] if m else None

    def kick(self, name):
        """The kept call of coil *name* made now (the gate closed): True when it went."""
        call = self.last.get(name)
        if call is None:
            return False
        orig, drv, a, kw, how = call
        try:
            if how in ("pulse", "future_pulse", "pulsed_patter", "schedule", "patter"):
                drv.pulse()             # the holder's eject as the game fires it on its own
            else:
                orig(drv, *a, **kw)
            return True
        except Exception:
            self.log("kick of %s failed: %s" % (name, traceback.format_exc()))
            return False


def play_class(rt):
    """The Play for the game the runtime *rt* is in."""
    own = getattr(rt, "PLAY", None)
    if own is not None:
        return own
    return ApiavPlay if getattr(rt.pad_snd(), "pad_apiav", False) else Play


class Play(object):
    """One play of a video mode; the runtime keeps one at a time."""

    def __init__(self, runtime, m, log):
        self.rt, self.m, self.log = runtime, m, log
        self.game = runtime.game
        self.v = m["vmode"]
        self.L = None
        self.layer = None
        self.ended = False
        self.result = (0, 0)          # PAD-2369: its score and what it paid
        self.start_paid = 0           # the start award the play paid: its total counts it, as Stern's

    # ------------------------------------------------------------ the screen and the ball, one play at a time
    def taken(self):
        """The game's other video mode (tools/padvm/padvm_proc.py: both flipper buttons at the plunger) is playing."""
        if getattr(self.game, "pad_vm_owner", None) != "rules":
            return False
        self.log("%s: not started: the game's other video mode is playing" % self.m["name"])
        return True

    def hold(self):
        """The ball held, the flippers dead, the ball search waiting; the start award paid."""
        g, v = self.game, self.v
        try:
            g.pad_vm_owner = "mode"
        except Exception:
            pass
        self.gate = Gate(g, self.log, (self.m.get("start") or [""])[0])
        try:
            self.gate.open()
        except Exception:
            self.log("vm %s: the coil gate failed: %s" % (v["slug"], traceback.format_exc()))
        self.flippers_off = False
        try:
            self.flippers_were = self.flippers_state()
            g.enable_flippers(False)
            self.flippers_off = True
        except Exception:
            self.log("vm %s: enable_flippers(False) failed: %s" % (v["slug"], traceback.format_exc()))
        self.search(True)
        if v["pay"][2] > 0:
            got = self.rt.pad_award_points(v["pay"][2])
            self.start_paid = got or 0
            self.m["total"] += got

    def flippers_state(self):
        """What the flippers go back to after the play."""
        return True

    def release(self, outside, why):
        """The gate open, the ball kicked out, the flippers and the ball search back: what the kick did, in words."""
        try:
            most = self.gate.most()
            self.gate.close()
            if most:
                coil = self.gate.holder_coil()
                kick = "; the game asked to fire %s while it held" % ", ".join("%s x%d" % kv for kv in most[:4])
                kick += ("; %s fired now (the ball kicked out)" % coil) if self.gate.kick(coil) else "; the kick did not go"
            else:
                kick = "; the game asked to fire nothing while it held"
        except Exception:
            kick = "; the gate: %s" % traceback.format_exc().splitlines()[-1]
        tilt = outside and "tilt" in why
        if self.flippers_off and not tilt:
            try:
                self.game.enable_flippers(self.flippers_were)
            except Exception:
                pass
        self.search(False)
        try:
            self.game.pad_vm_owner = None
        except Exception:
            pass
        return "%s; flippers %s" % (kick, "were never off" if not self.flippers_off else "left to the game" if tilt
                                    else "back" if self.flippers_were else "off, as they were")

    def pay(self, score):
        """The play's own score paid into the game's: its scale, and never under its floor."""
        scale, floor = self.v["pay"][:2]
        pts = max(score * scale, floor)
        paid = (self.rt.pad_award_points(pts) or 0) if pts > 0 else 0
        self.m["total"] += paid
        self.result = (score, paid)             # PAD-2369: for the mode's blocks
        self.log("vm %s: pays %d (%d x %d%s)" % (self.v["slug"], paid, score, scale,
                                                 ", its floor" if floor and pts == floor else ""))
        return paid

    # ------------------------------------------------------------ begin
    def begin(self):
        v = self.v
        if self.taken():
            return False
        pad = os.path.dirname(self.m["dir"].rstrip("/"))
        L = library(pad)
        if L is None:
            self.log("%s: not started: the engine library did not load (%s)" % (self.m["name"], _LIB[1]))
            return False
        err = L.pvm_load(v["pack"], len(v["pack"]))
        if err:
            self.log("%s: not started: the engine refused its pack (%d)" % (self.m["name"], err))
            return False
        self.L = L
        d = self.m["dir"]
        seed, level, offset = v["seed"], 0, 14
        self.replay, self.rec, self.holds, self.held, self.held_at = False, b"", [], False, -1
        try:
            rp = os.path.join(d, v["slug"] + ".replay")
            if os.path.isfile(rp):
                w = open(rp).read().split()
                for i in range(len(w) - 1):
                    if w[i] == "seed":
                        seed = int(w[i + 1])
                    elif w[i] == "level":
                        level = int(w[i + 1])
                    elif w[i] == "offset":
                        offset = int(w[i + 1])
                self.rec = bytearray(open(os.path.join(d, v["slug"] + ".inputs"), "rb").read())
                hp = os.path.join(d, v["slug"] + ".holds")
                if os.path.isfile(hp):
                    self.holds = [int(x) for x in open(hp).read().replace(",", " ").split() if x.isdigit()]
                self.replay = True
                self.log("vm %s: replay of %d steps, %d hold(s)" % (v["slug"], len(self.rec), len(self.holds)))
        except Exception:
            self.log("vm %s: the replay did not read: the buttons play (%s)" % (v["slug"], traceback.format_exc()))
            self.replay = False
        L.pvm_set_audio_offset(offset)
        L.pvm_start(seed, level)
        ok = 0
        for atlas, fn, w, h, nearest in v["pics"]:
            if L.pvm_atlas_file(atlas, os.path.join(d, fn).encode("utf-8"), w, h, 1 if nearest else 0) == 0:
                ok += 1
            else:
                self.log("vm %s: picture sheet %s did not read" % (v["slug"], fn))
        self.btn = [n or "" for n in v["buttons"]]
        self.t0 = self.began = self.stat_t = self.search_t = time.time()
        self.steps = self.behind = self.frames = 0
        self.draw_ms, self.draw_max = 0.0, 0.0
        self.last_in, self.nchg = 0, 0
        self.clip, self.clip_step, self.clip_done, self.clip_layer = -1, 0, False, None
        self.last_sub = -1
        self.tot_at = 0.0             # PAD-1849: the play is over and its total is up since (time.time()), else 0
        self.tot_pts = 0
        self.tot_a = -1
        self.tot_word = ""
        self.make_layer()             # first: nothing is held yet if the screen fails
        self.hold()
        self.log("vm %s: begins - %s, seed %d level %d, %d of %d picture sheet(s); ball %s; flippers %s; buttons %s; %s; "
                 "frame %dx%d on a %dx%d display" % (
                     v["slug"], v["title"], seed, level, ok, len(v["pics"]),
                     "held (the game's coil calls held back)" if self.gate.on else "NOT held",
                     "off" if self.flippers_off else "LIVE", " ".join(b or "-" for b in self.btn),
                     "buttons from the replay" if self.replay else "the cabinet's buttons", self.fw, self.fh,
                     self.dw, self.dh))
        return True

    def search(self, wait):
        bs = getattr(self.game, "ball_search", None)
        if bs is None:
            return
        try:
            if wait:
                (getattr(bs, "disable", None) or getattr(bs, "stop", None) or (lambda: None))()
            else:
                (getattr(bs, "enable", None) or (lambda: None))()
        except Exception:
            pass

    def make_layer(self):
        """Our layer: one frame the size of the game's display, its texture streamed from libpadvm's frames."""
        import sdl2
        from procgame import dmd
        from procgame.dmd.sdl2_displaymanager import sdl2_DisplayManager
        g = self.game
        self.dw, self.dh = int(getattr(g, "display_width", 0) or 0), int(getattr(g, "display_height", 0) or 0)
        if not (self.dw and self.dh):                       # American Pinball's older procgame: config.yaml
            from procgame import config
            self.dw = self.dw or int(config.value_for_key_path("dmd_dots_w", 0) or 1280)
            self.dh = self.dh or int(config.value_for_key_path("dmd_dots_h", 0) or 720)
        self.fw, self.fh = self.dw, self.dh
        dm = sdl2_DisplayManager.inst()
        tr = getattr(dm, "texture_renderer", None)
        ren = getattr(tr, "sdlrenderer", None) or getattr(tr, "renderer", None) or tr
        self.tex = sdl2.SDL_CreateTexture(ren, sdl2.SDL_PIXELFORMAT_ABGR8888, sdl2.SDL_TEXTUREACCESS_STREAMING,
                                          self.fw, self.fh)
        if not self.tex:
            raise RuntimeError("SDL_CreateTexture: %s" % sdl2.SDL_GetError())
        sdl2.SDL_SetTextureBlendMode(self.tex, sdl2.SDL_BLENDMODE_BLEND)
        self.frame = dmd.Frame(self.fw, self.fh)
        self.frame_own = self.frame.pySurface
        import sdl2.ext
        self.frame.pySurface = sdl2.ext.TextureSprite(self.tex.contents if hasattr(self.tex, "contents") else self.tex)
        self.stage_layer = dmd.FrameLayer(opaque=False, frame=self.frame)
        self.layer = self.stage_layer
        self.shown = False

    # ------------------------------------------------------------ the play
    def buttons(self):
        b = 0
        sw = getattr(self.game, "switches", None)
        for bit, name in ((IN_LEFT, self.btn[0]), (IN_RIGHT, self.btn[1]), (IN_ACTION, self.btn[2])):
            if not name:
                continue
            try:
                if getattr(sw, name).is_active():
                    b |= bit
            except Exception:
                pass
        return b

    def holding(self):
        d, slug = self.m["dir"], self.v["slug"]
        if self.held:
            go = ""
            try:
                p = os.path.join(d, slug + ".go")
                if os.path.isfile(p):
                    go = open(p).read().strip()
            except Exception:
                pass
            if go != str(self.held_at):
                return True
            self.held = False
            self.t0 = time.time() - self.steps / 60.0
            self.log("vm %s: goes on from step %d" % (slug, self.L.pvm_step_no()))
            return False
        sn = self.L.pvm_step_no()
        if sn in self.holds:
            self.holds.remove(sn)
            self.held, self.held_at = True, sn
            self.log("vm %s: held at step %d" % (slug, sn))
            return True
        return False

    def tick(self):
        """The runtime's mode_tick: the steps wall time owes, then the newest frame. Returns "won"/"lost" at the end."""
        if self.ended:
            return None
        L, v = self.L, self.v
        now = time.time()
        if self.tot_at:                # the total on the last frame, then the game has its screen back
            if (now - self.tot_at) * 1000.0 >= TOTAL_MS:
                self.finish(self.tot_word, False)
                return self.tot_word
            self.draw()
            return None
        if now - self.search_t >= 2.0:
            self.search_t = now
            self.search(True)
        due = int((now - self.t0) * 60.0)
        more = 1
        for k in range(4):
            if self.steps >= due or not more:
                break
            if self.replay and self.holding():
                break
            if self.replay:
                if self.steps >= len(self.rec):
                    self.finish("out of replayed buttons", False)
                    return "lost"
                inp = self.rec[self.steps]
            else:
                inp = self.buttons()
                if self.clip >= 0 and (self.clip_done or (self.clip_layer is None and L.pvm_step_no() - self.clip_step >= 120)):
                    inp |= IN_CLIP_DONE
                if (inp & 7) != self.last_in and self.nchg < 64:
                    self.nchg += 1
                    self.log("vm %s: step %d buttons %s%s%s" % (v["slug"], L.pvm_step_no(), "L" if inp & 1 else "-",
                                                                "R" if inp & 2 else "-", "A" if inp & 4 else "-"))
                self.last_in = inp & 7
            more = L.pvm_step(inp)
            self.steps += 1
            self.cues()
            self.events()
        if not self.held and self.steps + 4 < due:
            self.behind += due - self.steps
            self.t0 = now - self.steps / 60.0
        if now - self.stat_t >= 60.0:
            self.stat_t = now
            self.log("vm %s: %d steps so far, %d dropped by stalls, %d frames, %.2f ms a frame on average to draw" % (
                v["slug"], self.steps, self.behind, self.frames, self.draw_ms / self.frames if self.frames else 0.0))
        if not more:
            o = L.pvm_outcome()
            paid = self.pay(L.pvm_score())
            word = "won" if o == 1 else "lost"
            if not hasattr(L, "pvm_total"):
                self.finish(word, False)
                return word
            self.stop_clip()
            self.tot_at, self.tot_pts, self.tot_a, self.tot_word = now, self.start_paid + paid, -1, word
            self.log("vm %s: the play is over (%s): its total, %d points, stays on its last frame for %d ms" % (
                v["slug"], word, self.tot_pts, TOTAL_MS))
        self.draw()
        return None

    def upload(self, px):
        """libpadvm's finished frame onto our layer."""
        import sdl2
        sdl2.SDL_UpdateTexture(self.tex, None, ctypes.cast(px, ctypes.c_void_p), self.fw * 4)

    def free_layer(self):
        import sdl2
        self.frame.pySurface = self.frame_own
        sdl2.SDL_DestroyTexture(self.tex)

    def draw(self):
        L = self.L
        sn = L.pvm_step_no()
        if self.tot_at:                # the band fading in: the same list again, a frame a fade
            ms = (time.time() - self.tot_at) * 1000.0
            a = 256 if ms >= TOTAL_FADE_MS else int(ms * 256 / TOTAL_FADE_MS)
            if a != self.tot_a:
                L.pvm_total(1, self.tot_pts, a)
                if L.pvm_submit(self.fw, self.fh, 0 if L.pvm_cover() else STRAIGHT):
                    self.tot_a = a
        elif sn != self.last_sub and L.pvm_submit(self.fw, self.fh, 0 if L.pvm_cover() else STRAIGHT):
            self.last_sub = sn
        step = ctypes.c_uint32()
        px = L.pvm_take(ctypes.byref(step))
        if px and self.clip_layer is None:
            self.upload(px)
            self.frames += 1
            ms = L.pvm_draw_ms()
            self.draw_ms += ms
            self.draw_max = max(self.draw_max, ms)
            if self.frames == 1:
                self.log("vm %s: first frame at step %d, drawn in %.2f ms (%dx%d)" % (self.v["slug"], step.value, ms,
                                                                                    self.fw, self.fh))
            self.layer = self.stage_layer

    def cues(self):
        L = self.L
        buf = (ctypes.c_int32 * 64)()
        n = L.pvm_cues(buf, 16)
        for i in range(n):
            snd, op = buf[4 * i], buf[4 * i + 1]
            self.log("vm sound: step %d: cue %d op %d -> %s" % (L.pvm_step_no() - 1, snd, op, self.cue(snd, op)))

    def cue(self, snd, op):
        """One sound cue of the engine's (op 0 a sound, 1 the music, 2 quiet): what was done, in words."""
        have = self.v["sounds"].get(snd)
        try:
            if op == 0 and have:
                self.rt.pad_snd().play(self.rt.pad_register_file(self.m, have[1]))
                return "played"
            if op == 1 and have:
                self.music(have[1])
                return "the music"
            if op == 2:
                self.quiet()
                return "quiet"
        except Exception:
            return "failed: %s" % traceback.format_exc().splitlines()[-1]
        return "NOT on this machine"

    def music(self, name):
        self.rt.pad_snd().play_music(self.rt.pad_register_file(self.m, name, music=True), loops=-1)

    def quiet(self):
        self.rt.pad_snd().stop_music()

    def events(self):
        L, v = self.L, self.v
        buf = (ctypes.c_int32 * 256)()
        n = L.pvm_events(buf, 64)
        for i in range(n):
            t, a, b, c = buf[4 * i], buf[4 * i + 1], buf[4 * i + 2], buf[4 * i + 3]
            sn = L.pvm_step_no()
            if t == EV_CLIP_START:
                self.clip, self.clip_step, self.clip_done = a, sn, False
                self.stop_clip()
                f = v["clips"].get(a)
                if f and not self.replay:
                    self.play_clip(f)
                self.log("vm %s: step %d clip %d %s" % (v["slug"], sn, a, "plays full screen" if self.clip_layer is not None
                                                        else "(the replay says when it ends)" if self.replay
                                                        else "has no file: its card stands 2 s"))
            elif t == EV_CLIP_STOP:
                self.log("vm %s: step %d clip %d %s" % (v["slug"], sn, a, "skipped" if b else "ended"))
                self.clip = -1
                self.stop_clip()
            elif t == EV_PHASE_START:
                self.log("vm %s: step %d phase %d starts (try %d)" % (v["slug"], sn, a, b + 1))
            elif t == EV_PHASE_WON:
                self.log("vm %s: step %d phase %d WON, health %d" % (v["slug"], sn, a, c))
            elif t == EV_PHASE_LOST:
                self.log("vm %s: step %d phase %d LOST, %d tries left" % (v["slug"], sn, a, b))
            elif t == EV_FINISHED:
                self.log("vm %s: step %d FINISHED %s, score %d%s" % (v["slug"], sn, "WON" if a else "LOST", b,
                                                                     ", no hit taken" if c else ""))

    def play_clip(self, f):
        from procgame import dmd
        try:
            ml = movie(dmd, os.path.join(self.m["dir"], f), opaque=True, log=self.log)
            play = self

            def ended(*a, **k):
                play.clip_done = True
            for hook in ("add_frame_listener", "set_on_complete"):
                if hasattr(ml, hook):
                    try:
                        (ml.add_frame_listener(-1, ended) if hook == "add_frame_listener" else ml.set_on_complete(ended))
                        break
                    except Exception:
                        pass
            w, h = ml.get_width(), ml.get_height()
            k = min(float(self.dw) / max(1, w), float(self.dh) / max(1, h))
            nw, nh = max(1, int(w * k)), max(1, int(h * k))
            lay = dmd.ScaledLayer(nw, nh, ml) if (nw, nh) != (w, h) else ml
            lay.set_target_position((self.dw - nw) // 2, (self.dh - nh) // 2)
            self.clip_movie, self.clip_layer = ml, lay
            d = getattr(ml, "duration", 0)
            try:
                self.clip_len = float(d() if callable(d) else (d or 0))
            except Exception:
                self.clip_len = 0.0
            self.clip_t0 = time.time()
            self.layer = lay
        except Exception:
            self.log("vm clip %s: %s" % (f, traceback.format_exc().splitlines()[-1]))
            self.clip_layer = None

    def stop_clip(self):
        if self.clip_layer is not None:
            self.clip_layer = None
            self.layer = self.stage_layer

    def clip_tick(self):
        """A clip with no end callback: done when the movie layer says it has played out."""
        ml = getattr(self, "clip_movie", None)
        if self.clip_layer is None or ml is None:
            return
        for attr in ("is_done", "finished", "done"):
            v = getattr(ml, attr, None)
            if callable(v):
                v = v()
            if v:
                self.clip_done = True
                return
        if self.clip_len and time.time() - self.clip_t0 > self.clip_len + 0.3:
            self.clip_done = True

    # ------------------------------------------------------------ the end
    def finish(self, why, outside):
        if self.ended:
            return
        self.ended = True
        L, v = self.L, self.v
        h = L.pvm_hash()
        self.log("vm %s: END steps=%d hash=%016x outcome=%d score=%d (%s)" % (v["slug"], L.pvm_step_no(), h,
                                                                              L.pvm_outcome(), L.pvm_score(), why))
        kick = self.release(outside, why)
        self.stop_clip()
        self.layer = None
        try:
            self.free_layer()
        except Exception:
            pass
        L.pvm_free()
        self.log("vm %s: ended - %s%s; %d frames drawn, %.2f ms a frame on average (%.2f the most) on the "
                 "drawing thread; %.1f s" % (v["slug"], why, kick,
                                            self.frames, self.draw_ms / self.frames if self.frames else 0.0,
                                            self.draw_max, time.time() - self.began))


# ------------------------------------------------------------ PAD-2492: The Big Lebowski
class DpPlay(Play):
    """A play in Dutch Pinball's game (tools/proc_modes/padmodes_dp.py gives it to the runtime as PLAY).  The game shows
    a mode's ``fullres_layer`` over its dots at the screen's own size: our frame goes there.  ``layer`` is its dots: a
    clip, which the game plays as it plays its own."""
    fullres = None

    def flippers_state(self):       # off until the ball is launched: the game's own to turn on then
        return bool(getattr(self.game, "flippers_enabled", True))

    def make_layer(self):
        import dp
        import pygame
        self.dw, self.dh = [int(x) for x in dp.Display.instance.get_scaled_size()]
        self.fw, self.fh = self.dw, self.dh
        self.stage_full = dp.FrameLayer(False, pygame.Surface((self.fw, self.fh), pygame.SRCALPHA, 32))
        self.stage_layer = None
        self.fullres = self.stage_full
        self.bed, self.bed_file = None, ""

    def upload(self, px):
        import pygame
        self.stage_full.frame = pygame.image.frombuffer(ctypes.string_at(px, self.fw * self.fh * 4), (self.fw, self.fh),
                                                        "RGBA")

    def free_layer(self):
        self.fullres = None
        self.quiet()
        self.game_music(True)

    def play_clip(self, f):
        D = self.rt.pad_dmd()
        path = os.path.join(self.m["dir"], f)
        try:
            self.clip_len = D.movie_secs(path)
            self.clip_layer = D.MovieLayer(opaque=True, hold=True, repeat=False, movie_file_path=path)
            self.clip_movie, self.clip_t0 = self.clip_layer, time.time()
            self.layer, self.fullres = self.clip_layer, None
        except Exception:
            self.log("vm clip %s: %s" % (f, traceback.format_exc().splitlines()[-1]))
            self.clip_layer = None

    def stop_clip(self):
        self.clip_layer = None
        self.layer, self.fullres = None, self.stage_full

    def clip_tick(self):
        if self.clip_layer is not None and time.time() - self.clip_t0 > self.clip_len:
            self.clip_done = True

    def game_music(self, on):
        """The game's own songs silent under ours, then back as loud as they were."""
        self.rt.pad_snd().hush("video mode", not on)

    def music(self, name):
        self.quiet()
        self.game_music(False)
        self.bed = self.rt.pad_music_loop(os.path.join(self.m["dir"], name))

    def quiet(self):
        if self.bed is not None:
            self.bed.stop()
            self.bed = None
        self.game_music(False)


# ------------------------------------------------------------ PAD-2492: American Pinball's games with apiav
class NativeLink(object):
    """``vm/padvm.shared``, tools/padvm/padvm_pbio.c's shared_t: the play as apiav (the engine, the drawing) and the
    game's Python (the ball, the buttons, the sounds, the score) both see it.  Only our own fields are ever written."""
    MAGIC = 0x50564d31
    SIZE = 1100
    START, STOP, DONE, OUTCOME, SCORE, LV, PRESSES = 4, 8, 12, 16, 20, 24, 152
    WHY, STOP_WHY, OVER, SLUG, ALIVE, CUE_SEQ, CUES, NCUES = 664, 760, 856, 860, 960, 964, 968, 32

    def __init__(self, vm_dir):
        fd = os.open(os.path.join(vm_dir, "padvm.shared"), os.O_RDWR | os.O_CREAT, 0o666)
        try:
            if os.fstat(fd).st_size < self.SIZE:
                os.ftruncate(fd, self.SIZE)
            self.m = mmap.mmap(fd, self.SIZE)
        finally:
            os.close(fd)
        if self.u32(0) != self.MAGIC:
            self.m[:self.SIZE] = b"\0" * self.SIZE
            self.put(0, self.MAGIC)

    def u32(self, at):
        return struct.unpack_from("<I", self.m, at)[0]

    def i32(self, at):
        return struct.unpack_from("<i", self.m, at)[0]

    def put(self, at, n):
        struct.pack_into("<I", self.m, at, n & 0xffffffff)

    def text(self, at, size, s):
        self.m[at:at + size] = s.encode("utf-8")[:size - 1].ljust(size, b"\0")

    def start(self, slug, why):
        self.text(self.SLUG, 100, slug)
        self.text(self.WHY, 96, why)
        self.put(self.OVER, 0)
        self.put(self.START, self.u32(self.START) + 1)          # last: apiav looks at this one

    def stop(self, why):
        self.text(self.STOP_WHY, 96, why)
        self.put(self.STOP, self.u32(self.STOP) + 1)

    def button(self, slot, down, was):
        self.m[self.LV + slot:self.LV + slot + 1] = b"\1" if down else b"\0"
        if down and not was:
            self.put(self.PRESSES + 4 * slot, self.u32(self.PRESSES + 4 * slot) + 1)

    def close(self):
        self.m.close()


class ApiavPlay(Play):
    """A play whose engine and picture are in apiav: this side holds the ball, sends the buttons, plays the sounds the
    engine asks for and pays."""
    NO_ANSWER = 5.0                 # apiav draws all the time: this long with no frame of its = it has no runtime

    def begin(self):
        v = self.v
        if self.taken():
            return False
        vm = os.path.join(os.path.dirname(self.m["dir"].rstrip("/")), "vm")
        if not os.path.isfile(os.path.join(vm, v["slug"] + ".vmcfg")):
            self.log("%s: not started: %s is not in %s" % (self.m["name"], v["slug"], vm))
            return False
        S = self.S = NativeLink(vm)
        self.btn = [n or "" for n in v["buttons"]]
        self.was = self.buttons()
        self.search_t = self.began = time.time()
        self.alive, self.alive_t = S.u32(S.ALIVE), self.began
        self.done, self.cue_at, self.paid = S.u32(S.DONE), S.u32(S.CUE_SEQ), False
        self.hold()
        self.send(self.was, self.was)
        S.start(v["slug"], self.m["name"])
        self.log("vm %s: begins in the game's screen program - %s; ball %s; flippers %s; buttons %s" % (
            v["slug"], v["title"], "held (the game's coil calls held back)" if self.gate.on else "NOT held",
            "off" if self.flippers_off else "LIVE", " ".join(b or "-" for b in self.btn)))
        return True

    def send(self, now, was):
        for slot, bit in enumerate((IN_LEFT, IN_RIGHT, IN_ACTION)):
            self.S.button(slot, bool(now & bit), bool(was & bit))

    def tick(self):
        if self.ended:
            return None
        S, now, b = self.S, time.time(), self.buttons()
        self.send(b, self.was)
        self.was = b
        if now - self.search_t >= 2.0:
            self.search_t = now
            self.search(True)
        self.cues()
        alive = S.u32(S.ALIVE)
        if alive != self.alive:
            self.alive, self.alive_t = alive, now
        elif now - self.alive_t > self.NO_ANSWER:
            self.finish("the game's screen program does not answer", True)
            return "lost"
        if S.u32(S.OVER) and not self.paid:         # its total is on the screen now: the points with it
            self.paid = True
            self.pay(S.i32(S.SCORE))
        if S.u32(S.DONE) != self.done:
            word = "won" if S.i32(S.OUTCOME) == 1 else "lost"
            self.finish(word if S.i32(S.OUTCOME) >= 0 else "the video mode could not play", False)
            return word
        return None

    def cues(self):
        S = self.S
        seq = S.u32(S.CUE_SEQ)
        self.cue_at = max(self.cue_at, seq - S.NCUES)
        while self.cue_at < seq:
            c = S.i32(S.CUES + 4 * (self.cue_at % S.NCUES))
            self.cue_at += 1
            self.log("vm sound: cue %d op %d -> %s" % (c >> 8, c & 255, self.cue(c >> 8, c & 255)))

    def clip_tick(self):
        """A clip shows its card here (padvm_play.h)."""

    def finish(self, why, outside):
        if self.ended:
            return
        self.ended = True
        S = self.S
        if S.u32(S.DONE) == self.done:              # apiav still has it on the screen
            S.stop(why)
        if S.u32(S.OVER) and not self.paid:
            self.paid = True
            self.pay(S.i32(S.SCORE))
        self.send(0, 0)
        kick = self.release(outside, why)
        self.log("vm %s: ended - %s%s; %.1f s" % (self.v["slug"], why, kick, time.time() - self.began))
        S.close()
