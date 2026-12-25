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
"""
import ctypes
import os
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


class Play(object):
    """One play of a video mode; the runtime keeps one at a time."""

    def __init__(self, runtime, m, log):
        self.rt, self.m, self.log = runtime, m, log
        self.game = runtime.game
        self.v = m["vmode"]
        self.L = None
        self.layer = None

    # ------------------------------------------------------------ begin
    def begin(self):
        v, g = self.v, self.game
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
        self.ended = False
        self.tot_at = 0.0             # PAD-1849: the play is over and its total is up since (time.time()), else 0
        self.tot_pts = 0
        self.tot_a = -1
        self.tot_word = ""
        self.start_paid = 0           # the start award the play paid: its total counts it, as Stern's
        # the ball held, the flippers dead, the ball search waiting
        self.gate = Gate(g, self.log, (self.m.get("start") or [""])[0])
        try:
            self.gate.open()
        except Exception:
            self.log("vm %s: the coil gate failed: %s" % (v["slug"], traceback.format_exc()))
        self.flippers_off = False
        try:
            g.enable_flippers(False)
            self.flippers_off = True
        except Exception:
            self.log("vm %s: enable_flippers(False) failed: %s" % (v["slug"], traceback.format_exc()))
        self.search(True)
        if v["pay"][2] > 0:
            got = self.rt.pad_award_points(v["pay"][2])
            self.start_paid = got or 0
            self.m["total"] += got
        self.make_layer()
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
            pts = L.pvm_score() * v["pay"][0]
            if pts < v["pay"][1]:
                pts = v["pay"][1]
            paid = self.rt.pad_award_points(pts) if pts > 0 else 0
            self.m["total"] += paid
            self.log("vm %s: pays %d (%d x %d%s)" % (v["slug"], paid, L.pvm_score(), v["pay"][0],
                                                   ", its floor" if pts == v["pay"][1] and v["pay"][1] else ""))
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

    def draw(self):
        import sdl2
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
            sdl2.SDL_UpdateTexture(self.tex, None, ctypes.cast(px, ctypes.c_void_p), self.fw * 4)
            self.frames += 1
            ms = L.pvm_draw_ms()
            self.draw_ms += ms
            self.draw_max = max(self.draw_max, ms)
            if self.frames == 1:
                self.log("vm %s: first frame at step %d, drawn in %.2f ms (%dx%d)" % (self.v["slug"], step.value, ms,
                                                                                    self.fw, self.fh))
            self.layer = self.stage_layer

    def cues(self):
        L, v = self.L, self.v
        buf = (ctypes.c_int32 * 64)()
        n = L.pvm_cues(buf, 16)
        for i in range(n):
            snd, op = buf[4 * i], buf[4 * i + 1]
            did = "NOT on this machine"
            try:
                if op == 0 and snd in v["sounds"]:
                    key = self.rt.pad_register_file(self.m, v["sounds"][snd][1])
                    self.game.sound.play(key)
                    did = "played"
                elif op == 1 and snd in v["sounds"]:
                    key = self.rt.pad_register_file(self.m, v["sounds"][snd][1], music=True)
                    self.game.sound.play_music(key, loops=-1)
                    did = "the music"
                elif op == 2:
                    self.game.sound.stop_music()
                    did = "quiet"
            except Exception:
                did = "failed: %s" % traceback.format_exc().splitlines()[-1]
            self.log("vm sound: step %d: cue %d op %d -> %s" % (L.pvm_step_no() - 1, snd, op, did))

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
            ml = dmd.MovieLayer(opaque=True, hold=True, repeat=False, movie_file_path=os.path.join(self.m["dir"], f))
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
        L, v, g = self.L, self.v, self.game
        h = L.pvm_hash()
        self.log("vm %s: END steps=%d hash=%016x outcome=%d score=%d (%s)" % (v["slug"], L.pvm_step_no(), h,
                                                                              L.pvm_outcome(), L.pvm_score(), why))
        kick = ""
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
                g.enable_flippers(True)
            except Exception:
                pass
        self.search(False)
        self.stop_clip()
        self.layer = None
        try:
            import sdl2
            self.frame.pySurface = self.frame_own
            sdl2.SDL_DestroyTexture(self.tex)
        except Exception:
            pass
        L.pvm_free()
        self.log("vm %s: ended - %s%s; flippers %s; %d frames drawn, %.2f ms a frame on average (%.2f the most) on the "
                 "drawing thread; %.1f s" % (v["slug"], why, kick,
                                            "were never off" if not self.flippers_off else "left to the game" if tilt else "back",
                                            self.frames, self.draw_ms / self.frames if self.frames else 0.0,
                                            self.draw_max, time.time() - self.began))
