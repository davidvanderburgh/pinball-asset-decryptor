"""padvm_proc.py - a video mode inside a Python pinball game: Dutch Pinball's The Big Lebowski (PAD-1677, epic PAD-1654).

The Big Lebowski is a frozen Python 2.7 program on Dutch Pinball's own `dp` framework, pygame on SDL 1.2, a P3-ROC
(or, in the emulator, the framework's own fake board). tools/padvm/padvm_py.so runs this file in the game's own
interpreter, in each of its two processes (dp's `multiprocessed`: the screen is drawn by a forked child), early, so
it only installs itself; the rest happens as the game runs:

  THE RULES' PROCESS (MainProcess): a dp Mode of ours above every mode of the game's, its switch handlers on the play's
  buttons, which while a play runs answer SWITCH_STOP, so no mode of the game's sees them. A play starts when the
  ball is in the shooter lane, a ball is in progress and both flipper buttons are held `start` ms, or
  when <slug>.start names a token not started on yet. It turns the flippers off with the game's own enable_flippers
  (and back as they were), and keeps the launch coil from firing (`block`), so the ball waits in the lane. It ends on
  the engine's end, a tilt or slam (`ends`), or the ball leaving the lane; a play the engine ended itself, in a game,
  is paid into the player's score (its score times its scale, at least its floor).
  THE SCREEN'S PROCESS: the engine (libpadvm, the same code as every runtime's) steps as wall time passes at each
  pygame.display.flip / update, the buttons read from the shared levels, and its newest frame is blitted over the
  game's picture. Its last log line for a play is vmrun's END line.

The two share the play through $PADVM_DIR/padvm.shared (mmap). Proofs: <slug>.replay / .inputs / .holds / .go, as
every runtime reads them (tools/padvm/padvm_play.h). The log is $PADVM_DIR/padvm.log.

PAD-1796: the machine's health counts and crash records (Health, below): every switch event procgame hands the game
and every coil the game fires go to padvm_py.so (padvm_health.h), which writes $PADVM_DIR/pad_health.log every 60 s
and $PADVM_DIR/pad_crash.log, as the other makers' runtimes do.
"""
import ctypes
import mmap
import os
import struct
import sys
import time

DIR = os.environ.get("PADVM_DIR", "")
MAGIC = 0x50564d32
#: magic, start_seq, stop_seq, done_seq, outcome, score, levels L R A, presses L R A, why, stop_why
FMT = "<IIIIii3B3I96s96s"
SIZE = struct.calcsize(FMT)
IN_CLIP_DONE = 8


def say(msg, who=""):
    line = "%s\n" % msg
    try:
        sys.stderr.write("padvm%s: %s" % (who, line))
        with open(os.path.join(DIR, "padvm.log"), "a") as f:
            f.write(line)
    except Exception:
        pass


def by_mode(path):
    """A custom mode's own video mode (PAD-2492: a `by mode` line): it starts that one, never the buttons here."""
    with open(path) as f:
        return any(ln.split()[:2] == ["by", "mode"] for ln in f)


def read_cfg():
    """The first <slug>.vmcfg the game starts on its own: its lines as a dict of word lists."""
    for n in sorted(os.listdir(DIR)):
        if n.endswith(".vmcfg") and not by_mode(os.path.join(DIR, n)):
            slug = n[:-6]
            cfg = {"slug": slug}
            with open(os.path.join(DIR, n)) as f:
                for ln in f:
                    w = ln.split()
                    if w and not w[0].startswith("#"):
                        if w[0] == "pic":
                            cfg.setdefault("pics", []).append(w[1:])
                        else:
                            cfg[w[0]] = w[1:]
            return cfg
    return None


class Shared(object):
    """The play as both processes see it."""

    def __init__(self):
        p = os.path.join(DIR, "padvm.shared")
        fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o666)
        if os.fstat(fd).st_size < SIZE:
            os.write(fd, b"\0" * SIZE)
        self.m = mmap.mmap(fd, SIZE)
        os.close(fd)
        if self.get()[0] != MAGIC:
            self.put(MAGIC, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, b"", b"")

    def get(self):
        return list(struct.unpack(FMT, self.m[:SIZE]))

    def put(self, *v):
        self.m[:SIZE] = struct.pack(FMT, *v)

    def update(self, **kw):
        v = self.get()
        names = ["magic", "start", "stop", "done", "outcome", "score", "l", "r", "a", "pl", "pr", "pa", "why", "stop_why"]
        for k, x in kw.items():
            v[names.index(k)] = x.encode("utf-8")[:95] if isinstance(x, str) and k in ("why", "stop_why") else x
        self.put(*v)

    def field(self, name):
        names = ["magic", "start", "stop", "done", "outcome", "score", "l", "r", "a", "pl", "pr", "pa", "why", "stop_why"]
        x = self.get()[names.index(name)]
        return x.rstrip(b"\0").decode("utf-8", "replace") if name in ("why", "stop_why") else x


class SharedNative(Shared):
    """The same play, in the layout of tools/padvm/padvm_pbio.c's shared_t, for a title whose picture is drawn by a
    native program the runtime is preloaded into (American Pinball's apiav: `screen native` in the .vmcfg): the
    rules stay here, the engine and the drawing run there. The three buttons are its switch slots 0, 1 and 2 (the
    .vmcfg names them, so the native side takes the slots)."""
    PB_MAGIC = 0x50564d31
    PB_FMT = "<IIIIii128B128I96s96s"
    PB_SIZE = struct.calcsize(PB_FMT)                  # 856, the part of shared_t written here on every tick
    SLUG_AT, FILE_SIZE = 860, 1100                     # PAD-2492: shared_t's slug, and room for all of it

    def __init__(self):
        p = os.path.join(DIR, "padvm.shared")
        fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o666)
        try:
            os.fchmod(fd, 0o666)
        except OSError:
            pass
        if os.fstat(fd).st_size < self.FILE_SIZE:
            os.ftruncate(fd, self.FILE_SIZE)
        self.m = mmap.mmap(fd, self.FILE_SIZE)
        os.close(fd)
        if struct.unpack_from("<I", self.m, 0)[0] != self.PB_MAGIC:
            self.m[:self.FILE_SIZE] = b"\0" * self.FILE_SIZE
            struct.pack_into("<I", self.m, 0, self.PB_MAGIC)

    def name(self, slug):
        """The video mode the next start is for: a custom mode may have named another since."""
        self.m[self.SLUG_AT:self.SLUG_AT + 100] = slug.encode("utf-8")[:99].ljust(100, b"\0")

    def get(self):
        v = struct.unpack(self.PB_FMT, self.m[:self.PB_SIZE])
        lv, pr = v[6:134], v[134:262]
        return [MAGIC] + list(v[1:6]) + [lv[0], lv[1], lv[2], pr[0], pr[1], pr[2], v[262], v[263]]

    def put(self, *v):
        old = list(struct.unpack(self.PB_FMT, self.m[:self.PB_SIZE]))
        old[1:6] = v[1:6]
        old[6], old[7], old[8] = v[6], v[7], v[8]
        old[134], old[135], old[136] = v[9], v[10], v[11]
        old[262], old[263] = v[12], v[13]
        old[0] = self.PB_MAGIC
        self.m[:self.PB_SIZE] = struct.pack(self.PB_FMT, *old)


# ================================================================================================ the rules' process
class Rules(object):
    def __init__(self, cfg, shared):
        self.cfg, self.S = cfg, shared
        self.left, self.right, self.action = cfg["buttons"][:3]
        self.hide = cfg.get("hide", [])
        self.hold = (cfg.get("hold") or [None])[0]
        self.ends = cfg.get("ends", [])
        self.block = cfg.get("block", [])
        self.start_ms = int((cfg.get("start") or ["1000"])[0])
        self.scale, self.floor = [int(x) for x in (cfg.get("pay") or ["1", "0"])[:2]]
        self.playing = False
        self.mode = None
        self.both_since = 0
        self.token = None
        self.seen_done = 0
        self.flippers_were = None
        self.blocked = {}
        self.kept = 0
        self.end_why = None
        self.presses = [0, 0, 0]

    def make_mode(self, g):
        """A mode of ours above every mode of the game's: dp's (Dutch Pinball) or procgame's (American Pinball)."""
        if "dp.mode" in sys.modules:
            import dp.mode

            class PadVideoMode(dp.mode.Mode):
                """PAD's video mode: above every mode of the game's; its buttons are the play's while it runs."""

                def __init__(self):
                    dp.mode.Mode.__init__(self, 100000, False, False)   # always (attract too); a tilt keeps it
            return PadVideoMode()
        import procgame.game

        class PadVideoModePG(procgame.game.Mode):
            """PAD's video mode: above every mode of the game's; its buttons are the play's while it runs."""

            def __init__(self):
                procgame.game.Mode.__init__(self, g, 100000)
        return PadVideoModePG()

    def add_mode(self, g):
        if hasattr(self.mode, "add_self"):
            self.mode.add_self()
        else:
            g.modes.add(self.mode)

    def has(self, g, name):
        for get in (lambda: getattr(g.switches, name), lambda: g.switches[name]):
            try:
                if get() is not None:
                    return True
            except Exception:
                pass
        return False

    def pick(self, g, names):
        """The first of `a|b|c` the game has a switch (or coil) by: one .vmcfg fits every title of a maker."""
        for n in names.split("|"):
            if self.has(g, n) or self.coil(g, n) is not None:
                return n
        return None

    def install(self, g):
        self.left, self.right, self.action = [self.pick(g, n) for n in (self.left, self.right, self.action)]
        self.hide = [x for x in (self.pick(g, n) for n in self.hide) if x and x not in (self.left, self.right,
                                                                                       self.action)]
        self.ends = [x for x in (self.pick(g, n) for n in self.ends) if x]
        self.block = [x for x in (self.pick(g, n) for n in self.block) if x]
        self.hold = self.pick(g, self.hold) if self.hold else None
        m = self.make_mode(g)
        owned = [self.left, self.right, self.action] + self.hide
        for name in owned:
            for ev in ("active", "inactive"):
                m.add_switch_handler(name, ev, None, self._handler(name, ev == "active"))
        for name in self.ends:
            m.add_switch_handler(name, "active", None, self._end_handler(name))
        if self.hold:
            m.add_switch_handler(self.hold, "inactive", None, self._lane_handler())
        self.mode = m
        self.add_mode(g)
        self.seen_done = self.S.field("done")
        say("%s: the rules' part is in the game (its mode above the game's, buttons %s %s %s, ball held in %s)" % (
            self.cfg["slug"], self.left, self.right, self.action, self.hold), "[rules]")

    def _handler(self, name, active):
        rules = self
        idx = {self.left: 0, self.right: 1, self.action: 2}.get(name)

        def h(sw):
            if active and idx is not None:
                rules.presses[idx] += 1
            if rules.playing:
                if active:
                    rules.kept += 1
                return True                                  # SWITCH_STOP: no mode of the game's sees it
            return False
        return h

    def _end_handler(self, name):
        rules = self

        def h(sw):
            if rules.playing:
                rules.end_why = "switch %s (an end switch) went active" % name
            return False
        return h

    def _lane_handler(self):
        rules = self

        def h(sw):
            if rules.playing:
                rules.end_why = "the ball left the shooter lane"
            return False
        return h

    def level(self, g, name):
        for get in (lambda: getattr(g.switches, name), lambda: g.switches[name]):
            try:
                return 1 if get().is_active() else 0
            except Exception:
                pass
        return 0

    def token_new(self):
        try:
            with open(os.path.join(DIR, self.cfg["slug"] + ".start")) as f:
                t = f.read().strip()
        except (IOError, OSError):
            return False
        if t and t != self.token:
            self.token = t
            return True
        return False

    def coil(self, g, name):
        """The game's coil by name, or None (procgame's collections raise KeyError, not AttributeError)."""
        for get in (lambda: getattr(g.coils, name), lambda: g.coils[name]):
            try:
                c = get()
                if c is not None:
                    return c
            except Exception:
                pass
        return None

    def begin(self, g, why):
        self.playing = True
        self.kept = 0
        self.end_why = None
        self.flippers_were = bool(getattr(g, "flippers_enabled", True))
        g.enable_flippers(False)
        for name in self.block:                              # the launch coil fires nothing while it plays
            c = self.coil(g, name)
            if c is not None:
                self.blocked[name] = {k: c.__dict__.get(k) for k in ("pulse", "future_pulse", "enable", "patter",
                                                                      "pulsed_patter", "schedule")}
                for k in self.blocked[name]:
                    setattr(c, k, lambda *a, **kw: None)
        self.seen_done = self.S.field("done")
        g.pad_vm_owner = "rules"                             # PAD-2492: no custom mode starts its own meanwhile
        if isinstance(self.S, SharedNative):
            self.S.name(self.cfg["slug"])
        self.S.update(why=why, start=self.S.field("start") + 1)
        say("%s: the flippers off, %s held off; asked the screen to play it (%s)" % (
            self.cfg["slug"], " ".join(self.block) or "nothing", why), "[rules]")

    def finish(self, g, why, from_outside):
        self.playing = False
        g.pad_vm_owner = None
        if self.flippers_were is not None:
            g.enable_flippers(self.flippers_were)
        for name, kept in self.blocked.items():
            c = self.coil(g, name)
            for k, v in kept.items():
                if v is None:
                    c.__dict__.pop(k, None)
                else:
                    setattr(c, k, v)
        self.blocked = {}
        if from_outside:
            self.S.update(stop_why=why, stop=self.S.field("stop") + 1)
        note = ""
        if not from_outside and self.S.field("outcome") >= 0:
            pts = max(self.S.field("score") * self.scale, self.floor)
            try:
                p = g.current_player()
            except Exception:
                p = None
            if p is not None and getattr(g, "ball", 0):
                before = p.score
                p.score += pts
                note = "; paid %d into the game's score: %s %d -> %d" % (pts, getattr(p, "name", "the player"),
                                                                        before, p.score)
            else:
                note = "; not paid (%d): no game" % pts
        say("%s: the play is over for the rules (%s); %d presses of its buttons kept from the game; the flippers back "
            "(%s)%s" % (self.cfg["slug"], why, self.kept, self.flippers_were, note), "[rules]")

    def tick(self, g):
        if self.mode is None:
            self.install(g)
        elif self.mode not in g.modes.modes:                 # a game's start clears the queue (clear_modes): back in
            self.add_mode(g)
        if getattr(g, "pad_vm_owner", None) == "mode":       # PAD-2492: a custom mode's video mode has the screen,
            self.seen_done = self.S.field("done")            # the buttons and the shared play
            self.both_since = 0
            return
        lv = [self.level(g, n) for n in (self.left, self.right, self.action)]
        self.S.update(l=lv[0], r=lv[1], a=lv[2], pl=self.presses[0], pr=self.presses[1], pa=self.presses[2])
        if not self.playing:
            if self.token_new():
                self.begin(g, "asked for")
                return
            # in a game: a ball in progress (The Big Lebowski keeps the flippers off until the ball is launched, so
            # the flippers' state does not say it)
            ready = lv[0] and lv[1] and (not self.hold or self.level(g, self.hold)) and getattr(g, "ball", 0) > 0
            now = time.time()
            if self.start_ms <= 0 or not ready:
                self.both_since = 0
            elif not self.both_since:
                self.both_since = now
            elif (now - self.both_since) * 1000 >= self.start_ms:
                self.both_since = 0
                self.begin(g, "both flippers held, the ball in the shooter lane")
            return
        if self.S.field("done") != self.seen_done:
            self.seen_done = self.S.field("done")
            self.finish(g, "won" if self.S.field("outcome") == 1 else "lost", False)
        elif self.end_why:
            self.finish(g, self.end_why, True)


# ================================================================================================ the screen's process
class Screen(object):
    def __init__(self, cfg, shared):
        self.cfg, self.S = cfg, shared
        self.slug = cfg["slug"]
        self.lib = ctypes.CDLL(os.path.join(DIR, "libpadvm.so"))
        L = self.lib
        L.pvm_load.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
        L.pvm_atlas_file.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        L.pvm_start.argtypes = [ctypes.c_uint32, ctypes.c_int32]
        L.pvm_step.argtypes = [ctypes.c_uint32]
        L.pvm_step_no.restype = ctypes.c_uint32
        L.pvm_hash.restype = ctypes.c_uint64
        L.pvm_events.argtypes = [ctypes.POINTER(ctypes.c_int32), ctypes.c_int]
        L.pvm_submit.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
        L.pvm_take.argtypes = [ctypes.POINTER(ctypes.c_uint32)]
        L.pvm_take.restype = ctypes.c_void_p
        L.pvm_draw_ms.restype = ctypes.c_double
        with open(os.path.join(DIR, self.slug + ".vmpack"), "rb") as f:
            self.pack = f.read()
        self.on = False
        self.seen_start = shared.field("start")
        self.seen_stop = shared.field("stop")
        self.last = [0, 0, 0]
        self.surf = None
        self.ev = (ctypes.c_int32 * 256)()

    def path(self, ext):
        return os.path.join(DIR, "%s.%s" % (self.slug, ext))

    def begin(self, why):
        L = self.lib
        self.rec, self.holds, seed = None, [], int((self.cfg.get("seed") or ["1"])[0])
        try:
            w = open(self.path("replay")).read().split()
            seed = int(w[1])
            self.rec = bytearray(open(self.path("inputs"), "rb").read())
            if os.path.exists(self.path("holds")):
                self.holds = [int(x) for x in open(self.path("holds")).read().split()]
            say("%s: replay of %d steps, %d hold(s)" % (self.slug, len(self.rec), len(self.holds)))
        except (IOError, OSError, IndexError, ValueError):
            self.rec = None
        err = L.pvm_load(self.pack, len(self.pack))
        if err:
            say("%s: not started: the engine refused its pack (%d)" % (self.slug, err))
            self.S.update(outcome=-1, done=self.S.field("done") + 1)
            return
        ok = 0
        for n, fn, w_, h_ in [p[:4] for p in self.cfg.get("pics", [])]:
            near = 1 if [p for p in self.cfg["pics"] if p[0] == n and len(p) > 4 and p[4] == "nearest"] else 0
            if L.pvm_atlas_file(int(n), os.path.join(DIR, fn).encode("utf-8"), int(w_), int(h_), near) == 0:
                ok += 1
        L.pvm_start(seed, 0)
        if isinstance(self.surf, tuple):
            import sdl2
            sdl2.SDL_DestroyTexture(self.surf[0])
        self.on, self.steps, self.t0, self.clip, self.clip_step = True, 0, time.time(), -1, 0
        self.last = list(self.S.get()[9:12])                       # presses before the play are not its taps
        self.held, self.held_at, self.frames, self.draw_ms, self.last_sub, self.nchg, self.last_in = (
            False, 0, 0, 0.0, None, 0, 0)
        self.surf = None
        say("%s: begins (%s) - %s, seed %d, %d of %d picture sheets, %s" % (
            self.slug, why, " ".join(self.cfg.get("title", [])), seed, ok, len(self.cfg.get("pics", [])),
            "buttons from the replay" if self.rec is not None else "the cabinet's buttons"))

    def end(self, why):
        L = self.lib
        if not self.on:
            return
        self.on = False
        say("%s: ends - %s; %d steps, %d frames, %.2f ms a frame to draw" % (
            self.slug, why, self.steps, self.frames, self.draw_ms / self.frames if self.frames else 0.0))
        say("%s: END steps=%d hash=%016x outcome=%d score=%d" % (self.slug, self.steps, L.pvm_hash(),
                                                                 L.pvm_outcome(), L.pvm_score()))
        L.pvm_free()
        if isinstance(self.surf, tuple):                           # the SDL2 path's texture
            import sdl2
            sdl2.SDL_DestroyTexture(self.surf[0])
        self.surf = None

    def holding(self):
        if self.held:
            try:
                go = open(self.path("go")).read().strip()
            except (IOError, OSError):
                go = ""
            if go != str(self.held_at):
                return True
            self.held = False
            self.t0 = time.time() - self.steps / 60.0
            say("%s: goes on from step %d" % (self.slug, self.lib.pvm_step_no()))
            return False
        sn = self.lib.pvm_step_no()
        if sn in self.holds:
            self.holds.remove(sn)
            self.held, self.held_at = True, sn
            say("%s: held at step %d" % (self.slug, sn))
            return True
        return False

    def buttons(self):
        v = self.S.get()
        lv, pr = v[6:9], v[9:12]
        b = 0
        for k in range(3):
            if lv[k] or pr[k] != self.last[k]:
                b |= 1 << k
            self.last[k] = pr[k]
        return b

    def events(self):
        L = self.lib
        n = L.pvm_events(self.ev, 64)
        for k in range(n):
            t, a, b, c = self.ev[k * 4:k * 4 + 4]
            sn = L.pvm_step_no()
            if t == 1:
                self.clip, self.clip_step = a, sn
                say("%s: step %d clip %d (no file: it stands 120 steps)" % (self.slug, sn, a))
            elif t == 2:
                self.clip = -1
            elif t == 3:
                say("%s: step %d phase %d starts (try %d)" % (self.slug, sn, a, b + 1))
            elif t == 4:
                say("%s: step %d phase %d WON, health %d" % (self.slug, sn, a, c))
            elif t == 5:
                say("%s: step %d phase %d LOST, %d tries left" % (self.slug, sn, a, b))

    def tick(self):
        L = self.lib
        if self.S.field("start") != self.seen_start:
            self.seen_start = self.S.field("start")
            self.seen_stop = self.S.field("stop")
            self.end("a new play was asked for")
            self.begin(self.S.field("why"))
            return
        if not self.on:
            return
        if self.S.field("stop") != self.seen_stop:
            self.seen_stop = self.S.field("stop")
            self.end(self.S.field("stop_why"))
            return
        due = int((time.time() - self.t0) * 60)
        more = 1
        k = 0
        while k < 4 and self.steps < due and more:
            k += 1
            if self.rec is not None and self.holding():
                break
            if self.rec is not None:
                if self.steps >= len(self.rec):
                    return self.finish(-1, "out of replayed buttons")
                b = self.rec[self.steps]
            else:
                b = self.buttons()
                if self.clip >= 0 and L.pvm_step_no() - self.clip_step >= 120:
                    b |= IN_CLIP_DONE
                if (b & 7) != self.last_in and self.nchg < 64:
                    self.nchg += 1
                    say("%s: step %d buttons %s%s%s" % (self.slug, L.pvm_step_no(), "L" if b & 1 else "-",
                                                        "R" if b & 2 else "-", "A" if b & 4 else "-"))
                self.last_in = b & 7
            more = L.pvm_step(b)
            self.steps += 1
            self.events()
        if not self.held and self.steps + 4 < due:
            self.t0 = time.time() - self.steps / 60.0                  # a stall: not owed
        if not more:
            self.finish(L.pvm_outcome(), "won" if L.pvm_outcome() == 1 else "lost")

    def finish(self, outcome, why):
        self.S.update(outcome=outcome, score=self.lib.pvm_score())
        self.end(why)
        self.S.update(done=self.S.field("done") + 1)

    def draw(self, screen):
        import pygame
        L = self.lib
        if not self.on or screen is None:
            return
        W, H = screen.get_size()
        sn = L.pvm_step_no()
        if sn != self.last_sub and L.pvm_submit(W, H, 2):             # PVM_STRAIGHT: pygame blends straight alpha
            self.last_sub = sn
        st = ctypes.c_uint32(0)
        px = L.pvm_take(ctypes.byref(st))
        if px:
            self.surf = pygame.image.frombuffer(ctypes.string_at(px, W * H * 4), (W, H), "RGBA")
            self.frames += 1
            self.draw_ms += L.pvm_draw_ms()
            if self.frames == 1:
                say("%s: first frame at step %d, drawn in %.2f ms (%dx%d)" % (self.slug, st.value, L.pvm_draw_ms(),
                                                                              W, H))
        if self.surf is not None:
            screen.blit(self.surf, (0, 0))

    def draw_sdl2(self, renderer):
        """The frame over a pySDL2 renderer's picture, just before it is presented (SkeletonGame's flip): its own
        streaming texture, the renderer's target, scale, viewport and clip put back after."""
        import sdl2
        L = self.lib
        if not self.on:
            return
        r = getattr(renderer, "sdlrenderer", None) or getattr(renderer, "renderer", None) or renderer
        tgt = sdl2.SDL_GetRenderTarget(r)
        sdl2.SDL_SetRenderTarget(r, None)
        w, h = ctypes.c_int(0), ctypes.c_int(0)
        sdl2.SDL_GetRendererOutputSize(r, ctypes.byref(w), ctypes.byref(h))
        W, H = w.value, h.value
        sn = L.pvm_step_no()
        if sn != self.last_sub and L.pvm_submit(W, H, 2):             # straight alpha: SDL's BLEND
            self.last_sub = sn
        st = ctypes.c_uint32(0)
        px = L.pvm_take(ctypes.byref(st))
        if self.surf is None or self.surf[1:] != (r, W, H):
            if self.surf is not None:
                sdl2.SDL_DestroyTexture(self.surf[0])
            t = sdl2.SDL_CreateTexture(r, sdl2.SDL_PIXELFORMAT_ABGR8888, sdl2.SDL_TEXTUREACCESS_STREAMING, W, H)
            sdl2.SDL_SetTextureBlendMode(t, sdl2.SDL_BLENDMODE_BLEND)
            self.surf, self.have = (t, r, W, H), False
        if px:
            sdl2.SDL_UpdateTexture(self.surf[0], None, ctypes.c_void_p(px), W * 4)
            self.have = True
            self.frames += 1
            self.draw_ms += L.pvm_draw_ms()
            if self.frames == 1:
                say("%s: first frame at step %d, drawn in %.2f ms (%dx%d)" % (self.slug, st.value, L.pvm_draw_ms(),
                                                                              W, H))
        if self.have:
            sx, sy = ctypes.c_float(1), ctypes.c_float(1)
            vp, clip = sdl2.SDL_Rect(), sdl2.SDL_Rect()
            sdl2.SDL_RenderGetScale(r, ctypes.byref(sx), ctypes.byref(sy))
            sdl2.SDL_RenderGetViewport(r, ctypes.byref(vp))
            sdl2.SDL_RenderGetClipRect(r, ctypes.byref(clip))
            clipped = clip.w > 0 and clip.h > 0
            sdl2.SDL_RenderSetScale(r, 1.0, 1.0)
            sdl2.SDL_RenderSetViewport(r, None)
            sdl2.SDL_RenderSetClipRect(r, None)
            sdl2.SDL_RenderCopy(r, self.surf[0], None, sdl2.SDL_Rect(0, 0, W, H))
            sdl2.SDL_RenderSetScale(r, sx.value, sy.value)
            sdl2.SDL_RenderSetViewport(r, ctypes.byref(vp))
            sdl2.SDL_RenderSetClipRect(r, ctypes.byref(clip) if clipped else None)
        sdl2.SDL_SetRenderTarget(r, tgt)


# ================================================================================================ PAD-1796: health
#: procgame's switch events (pinproc's EventType...): closed / open, debounced or not
SW_CLOSED, SW_OPEN = (1, 3), (2, 4)


class Health(object):
    """The health counts, in padvm_py.so (C: padvm_health.h): preloaded (the emulator, Dutch Pinball's machine) or
    beside this file (American Pinball's machine, where the game's own Python runs this file). Counted where the game
    talks to the board: GameController.process_event (each switch event) and the Driver calls that fire a coil
    (pulse, future_pulse, pulsed_patter: a pulse; patter, or schedule with no end: held on; enable is a schedule).
    Lamps are drivers too: only the game's coils count. The board's own rules (flippers, slings: switch_update_rule)
    fire with no call from the game, so they are not counted. Dutch Pinball's dp is procgame's own copy under its
    names: dp.main.Main.process_event, dp.driver.Driver, the coils on Main.instance."""

    def __init__(self, lib):
        self.lib = lib
        self.coils = None
        self.busy = False
        self.held = set()                                  # coils on from a hold call, until let go
        self.dp = "procgame.game" not in sys.modules       # Dutch Pinball: dp, procgame's own copy under its names

    @staticmethod
    def load():
        """The preloaded padvm_py.so (by the path this process mapped it from: a frozen game's ctypes may not take
        None), else the one beside this file."""
        paths = [None, os.path.join(DIR, "padvm_py.so")]
        try:
            with open("/proc/self/maps") as f:
                paths[1:1] = sorted(set(ln.split()[-1] for ln in f if ln.rstrip().endswith("/padvm_py.so")))
        except (IOError, OSError):
            pass
        why = []
        for path in paths:
            try:
                lib = ctypes.CDLL(path)
                lib.padvm_health_init.argtypes = [ctypes.c_char_p]
                lib.padvm_health_error.argtypes = [ctypes.c_char_p]
                return lib
            except Exception as e:
                why.append("%s: %r" % (path, e))
        say("health: no padvm_py.so here (%s): no health counts" % "; ".join(why))
        return None

    def is_coil(self, drv):
        if self.coils is None:
            try:
                game = getattr(drv, "game", None) or sys.modules["dp.main"].Main.instance
                coils = game.coils
                items = coils.values() if hasattr(coils, "values") else list(coils)
                self.coils = set(int(c.number) for c in items)
                say("health: counting %d coils: %s" % (len(self.coils), " ".join("%d" % n for n in sorted(self.coils))))
            except Exception as e:
                self.coils = set()
                say("health: no coil list: %r" % (e,))
        return drv.number in self.coils

    def coil(self, drv, hold):
        try:
            if self.is_coil(drv):
                n = int(drv.number)
                if hold and n in self.held:                # the same hold again while it is on: no new fire
                    return
                if hold:
                    self.held.add(n)
                else:
                    self.held.discard(n)
                self.lib.padvm_health_coil(n, 1 if hold else 0)
        except Exception:
            pass

    def install(self):
        if self.dp:
            import dp.main
            import dp.driver
            gc, driver = dp.main.Main, dp.driver.Driver
        else:
            import procgame.game
            from procgame.game import gameitems
            gc, driver = procgame.game.GameController, gameitems.Driver
        lib, me = self.lib, self
        pe0 = gc.process_event

        def process_event(game, event, *a, **k):
            try:
                kind = event.get("type")
                if kind in SW_CLOSED or kind in SW_OPEN:
                    lib.padvm_health_switch(int(event["value"]), 1 if kind in SW_CLOSED else 0)
            except Exception:
                pass
            return pe0(game, event, *a, **k)
        gc.process_event = process_event

        def wrap(name, kind):
            f0 = driver.__dict__.get(name)
            if f0 is None:
                return

            def fired(drv, *a, **k):
                if me.busy:                                # called from within another (dp's patter): counted once
                    return f0(drv, *a, **k)
                me.busy = True
                try:
                    r = f0(drv, *a, **k)                   # a bad argument raises before anything is counted
                finally:
                    me.busy = False
                try:
                    hold = kind(drv, a, k)
                except Exception:
                    hold = None
                if hold is not None:
                    me.coil(drv, hold)
                return r
            setattr(driver, name, fired)

        def arg(a, k, i, name, default):
            return a[i] if len(a) > i else k.get(name, default)
        # the board's own reading: 0 ms of drive, or a schedule or patter with no end, is on until let go
        def ms(d, a, k):
            m = arg(a, k, 0, "milliseconds", None)
            return getattr(d, "default_pulse_time", 1) if m is None else m
        wrap("pulse", lambda d, a, k: ms(d, a, k) == 0)
        wrap("future_pulse", lambda d, a, k: ms(d, a, k) == 0)
        wrap("patter", lambda d, a, k: True)
        wrap("pulsed_patter", lambda d, a, k: arg(a, k, 2, "run_time", 0) == 0)
        def let_go(d):
            me.held.discard(int(d.number))
        def schedule(d, a, k):
            if not arg(a, k, 0, "schedule", 0):
                return let_go(d)
            return arg(a, k, 1, "cycle_seconds", 0) == 0
        wrap("schedule", schedule)
        wrap("disable", lambda d, a, k: let_go(d))

        hook0 = sys.excepthook

        def excepthook(kind, value, tb):
            try:
                import traceback
                where = traceback.extract_tb(tb)[-1] if tb else None
                text = "%s: %s" % (kind.__name__, value)
                if where:
                    text += " (%s line %d, in %s)" % (os.path.basename(where[0]), where[1], where[2])
                lib.padvm_health_error(text[:400].encode("utf-8", "replace"))
            except Exception:
                pass
            return hook0(kind, value, tb)
        sys.excepthook = excepthook


def _health():
    """Counts on, whether or not a video mode is set up; never into the game."""
    try:
        import multiprocessing
        if not ("procgame.game" in sys.modules or "dp.main" in sys.modules) or                 multiprocessing.current_process().name != "MainProcess":
            return
        lib = Health.load()
        if lib is None:
            return
        lib.padvm_health_init(DIR.encode("utf-8"))
        Health(lib).install()
    except Exception as e:
        say("health: not counting: %r" % (e,))


# ================================================================================================ putting it in
class Buttons(object):
    """PAD-2373: remote buttons.  The app, over the machine's own remote access, writes "<deadline> [sure] <button> ..."
    into CTL and the game hears those buttons as pressed until the deadline (uptime in 1/100 s); what it is and why it is
    safe is told in tools/jjp_emu/pad_buttons.h, whose words this reads.  Off unless the title folder's buttons.cfg says
    "remote_buttons = on"; the same file names the game's own switches ("enter = enter", and "door = coinDoor 0": the
    door switch, and whether it is active with the door open)."""
    CTL, STATE, MAX_CS = "/dev/shm/pad-buttons", "/dev/shm/pad-buttons.state", 300
    NAMES = ("back", "minus", "plus", "enter", "start", "left", "right")

    def __init__(self, cfg):
        self.sw = dict((n, cfg[n][0]) for n in self.NAMES if cfg.get(n))
        door = cfg.get("door") or []
        self.door = (door[0], door[1] == "1") if len(door) > 1 else None
        self.down, self.have, self.next, self.said, self.was = {}, None, 0, 0, None

    @staticmethod
    def cfg():
        """The title folder's buttons.cfg as {key: [words]}, or None when the option is off."""
        for d in (DIR, os.path.join(DIR, "modes"), os.path.join(DIR, "..", "modes")):
            out = {}
            try:
                with open(os.path.join(d, "buttons.cfg")) as f:
                    for line in f:
                        k, eq, v = line.split("#")[0].partition("=")
                        if eq:
                            out[k.strip()] = v.split()
            except (IOError, OSError):
                continue
            return out if out.get("remote_buttons") == ["on"] else None
        return None

    @staticmethod
    def now():
        with open("/proc/uptime") as f:
            return int(float(f.read().split()[0]) * 100)

    def switch(self, game, name):
        try:
            return game.switches[int(name) if name.isdigit() else name]
        except Exception:
            return None

    def door_word(self, game):
        if self.door is None:
            return "none"
        s = self.switch(game, self.door[0])         # a door the game does not have, or cannot be read, is shut
        return "open" if s is not None and bool(s.is_active()) == self.door[1] else "shut"

    def wanted(self, door, now):
        try:
            fd = os.open(self.CTL, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK)
        except OSError:
            return ()
        try:
            words = os.read(fd, 160).decode("ascii", "replace").split()
        finally:
            os.close(fd)
        if door == "shut" or not words or not words[0].isdigit() or not 0 < int(words[0]) - now <= self.MAX_CS:
            return ()
        return () if door == "none" and "sure" not in words else [w for w in words[1:] if w in self.have]

    def say_state(self, door, now):
        if door == self.was and 0 <= now - self.said < 100:
            return
        self.was, self.said = door, now
        fd = os.open(self.STATE, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK, 0o644)
        try:            # one write of the whole line, then the old tail off: a reader never finds the file empty
            line = ("pad1 %d %s %s\n" % (now, door, " ".join(n for n in self.NAMES if n in self.have))).encode("ascii")
            os.ftruncate(fd, os.write(fd, line))
        finally:
            os.close(fd)

    def event(self, name, on):
        s = self.have[name]
        closed = on != (str(getattr(s, "type", "NO")).upper() == "NC")
        return {"type": (1 if closed else 2) if getattr(s, "debounce", True) else (3 if closed else 4),
                "value": s.number, "time": None}

    def events(self, game):
        """What changed since the last look, as the board's own events."""
        t = time.time()
        if 0 <= self.next - t < 1:
            return []
        self.next = t + 0.01
        if self.have is None:
            self.have = dict((n, s) for n, s in ((n, self.switch(game, self.sw[n])) for n in self.NAMES if n in self.sw) if s)
            say("remote buttons: on, %s, %s" % (" ".join(n for n in self.NAMES if n in self.have) or "no button found",
                                                "only while the coin door is open" if self.door else "no door switch"))
        out = []
        try:
            now, door = self.now(), self.door_word(game)
            want = self.wanted(door, now)
            self.say_state(door, now)
        except Exception as e:                      # nothing readable: nothing stays pressed
            want = ()
            if self.was != "error":
                self.was = "error"
                say("remote buttons: %r" % (e,))
        for n in self.NAMES:
            if (n in want) != (n in self.down):
                out.append(self.event(n, n in want))
                if n in want:
                    self.down[n] = 1
                    say("remote buttons: %s pressed" % n)
                else:
                    del self.down[n]
        return out

    def install(self, gc):
        """Behind the board's own events, before the game goes through them."""
        me = self
        if hasattr(gc, "get_events"):
            get0 = gc.get_events

            def get_events(game, *a, **k):
                return list(get0(game, *a, **k) or ()) + me.events(game)
            gc.get_events = get_events
            return
        tick0 = gc.tick

        def tick(game, *a, **k):
            for e in me.events(game):
                game.process_event(e)
            return tick0(game, *a, **k)
        gc.tick = tick


def _buttons():
    """Remote buttons, with or without modes; never into the game."""
    try:
        import multiprocessing
        cfg = Buttons.cfg()
        if cfg is None or multiprocessing.current_process().name != "MainProcess":
            return
        if "dp.main" in sys.modules or "procgame.game" not in sys.modules:
            import dp.main
            gc = dp.main.Main
        else:
            gc = sys.modules["procgame.game"].GameController
        if not getattr(gc, "_pad_buttons", False):
            gc._pad_buttons = True
            Buttons(cfg).install(gc)
    except Exception as e:
        say("remote buttons: off: %r" % (e,))


def _modes():
    """PAD-2155: custom modes in a dp game (The Big Lebowski). padmodes_dp.py beside this file (pad/vm on the machine,
    with padmodes_proc.py and the modes/ folder) puts the shared mode runtime into the game: in the rules' process on
    the game's tick, in the screen's process on the display's flip. A procgame game (American Pinball) gets its modes
    another way (padmodes_proc.attach), so this is dp only. Never into the game."""
    p = os.path.join(DIR, "padmodes_dp.py")
    if not (DIR and os.path.isfile(p)) or ("procgame.game" in sys.modules and "dp.main" not in sys.modules):
        return
    try:
        mod = sys.modules.get("padmodes_dp")
        if mod is None:
            import imp
            mod = imp.load_source("padmodes_dp", p)
        mod.install()
    except Exception as e:
        say("custom modes: not loaded: %r" % (e,))


def _install():
    import multiprocessing
    _health()
    _buttons()
    _modes()
    cfg = read_cfg()
    if not cfg or "buttons" not in cfg:
        say("no video mode in %s" % DIR)
        return
    native = (cfg.get("draw") or [""])[0] == "native"   # the picture is drawn by a native program (apiav)
    shared = SharedNative() if native else Shared()
    if "procgame.game" in sys.modules and "dp.main" not in sys.modules:
        _install_procgame(cfg, shared)
        return
    if multiprocessing.current_process().name == "MainProcess":
        import dp.main
        rules = Rules(cfg, shared)
        cls = dp.main.Main
        orig = cls.tick

        def tick(self, *a, **k):
            r = orig(self, *a, **k)
            try:
                rules.tick(self)
            except Exception as e:                                   # never into the game
                say("the rules' part stopped: %r" % (e,), "[rules]")
                cls.tick = orig
            return r
        cls.tick = tick
        say("%s: %s ready in the rules' process" % (cfg["slug"], " ".join(cfg.get("title", []))), "[rules]")
    else:
        import pygame
        screen = Screen(cfg, shared)
        flip, update = pygame.display.flip, pygame.display.update

        def overlay():
            try:
                screen.tick()
                screen.draw(pygame.display.get_surface())
            except Exception as e:
                say("the screen's part stopped: %r" % (e,), "[screen]")
                pygame.display.flip, pygame.display.update = flip, update

        def flip_(*a):
            overlay()
            return flip(*a)

        def update_(*a):
            overlay()
            return update(*a)
        pygame.display.flip, pygame.display.update = flip_, update_
        say("%s: %s ready in the screen's process" % (cfg["slug"], " ".join(cfg.get("title", []))), "[screen]")



def _install_procgame(cfg, shared):
    """American Pinball (SkeletonGame on procgame): one process; the rules' part on GameController.tick, the screen's
    on the HD display manager's flip (its renderer, just before it is presented)."""
    import procgame.game
    rules = Rules(cfg, shared)
    gc_cls = procgame.game.GameController
    tick0 = gc_cls.tick
    if isinstance(shared, SharedNative):
        # an apiav title (Barry-O's BBQ, Hot Wheels, Galactic Tank Force): the game draws nothing itself, apiav does;
        # the runtime preloaded into apiav (padvm_pbio.so) plays and draws, these rules hold the game
        def tick_rules(self, *a, **k):
            r = tick0(self, *a, **k)
            try:
                rules.tick(self)
            except Exception as e:                                   # never into the game
                say("the rules' part stopped: %r" % (e,), "[rules]")
                gc_cls.tick = tick0
            return r
        gc_cls.tick = tick_rules
        say("%s: %s ready in the game (procgame: the rules on its tick; the picture drawn in apiav)" % (
            cfg["slug"], " ".join(cfg.get("title", []))))
        return
    from procgame.dmd import sdl2_displaymanager as SDM
    screen = Screen(cfg, shared)
    dm_cls = SDM.sdl2_DisplayManager
    flip0 = dm_cls.flip

    def tick(self, *a, **k):
        r = tick0(self, *a, **k)
        try:
            rules.tick(self)
        except Exception as e:                                       # never into the game
            say("the rules' part stopped: %r" % (e,), "[rules]")
            gc_cls.tick = tick0
        return r

    def flip(self, *a, **k):
        try:
            screen.tick()
            screen.draw_sdl2(self.texture_renderer)
        except Exception as e:
            say("the screen's part stopped: %r" % (e,), "[screen]")
            dm_cls.flip = flip0
        return flip0(self, *a, **k)
    gc_cls.tick, dm_cls.flip = tick, flip
    say("%s: %s ready in the game (procgame: the rules on its tick, the picture on its display's flip)" % (
        cfg["slug"], " ".join(cfg.get("title", []))))



if __name__ == "padvm_health":     # PAD-1796: a game whose modes run on a runtime of their own (Spooky's Rick and Morty)
    _health()
    _buttons()
else:
    _install()
