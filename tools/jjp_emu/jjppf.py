#!/usr/bin/env python3
"""The JJP rig's virtual playfield: the Spike 2 playfield page, for a JJP game.

PAD-1956, David: "let's make the jjp emulator virtual playfield window look
more like styled like we did for the spike 2 emulator (and add any necessary
features that are missing)."

The Tk switch matrix (jjpsw.py) drew the playfield photo with every lamp the
game knows on top of it - the cabinet's own lights as well, which sat as two
white columns down the photo's edges - beside a tree of every switch.  This
host serves the page the Stern, AP and Spooky rigs already share
(spike2_emu/pfpage) instead:

  * the photo with the switches, inserts and coils on it, as on Spike 2;
  * the cabinet's lights (rails, cabinet sides, back panel, topper, buttons)
    in the cabinet column beside it, not over the playfield;
  * the BALLS panel (Plunge, Drain, Reset balls), the coin door, the four
    service buttons and the cabinet keys, each a click or its key;
  * Pause, the app's Volume / Mute, and the counts in the side panel.

It runs in WSL next to the shared switch block, reusing jjpsw.py's model
(SwitchShm, the LED pages, the ball feeder), with a small timer thread where
Tk had its ``after``.  The window is a Windows one: PAD's own Windows Python
opens it with ``pfweb.py --url`` (pywebview, Edge WebView2), so it looks and
behaves like the Spike 2 window.  Without a Windows Python it opens the way
pfweb does anywhere else.  The title stays "JJP switch matrix", the name the
rig's scripts and the app's tidy-up after Stop know it by.
"""
import argparse
import jjpslot  # noqa: E402  this rig slot's own files (PAD-2071)
import heapq
import itertools
import json
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SPIKE = os.path.join(os.path.dirname(HERE), "spike2_emu")
for _p in (HERE, SPIKE, os.path.join(os.path.dirname(HERE), "ap_emu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pfweb                                                     # noqa: E402
import ballpath  # noqa: E402  PAD-1975: balls on the picture
import autoplay  # noqa: E402  PAD-1978: the auto-player
import pfplay  # noqa: E402  PAD-1978: PLAY & FILM
import jjpball                                                   # noqa: E402
import jjpsw                                                     # noqa: E402
import seed_rest                                                 # noqa: E402
from appf import SERVICE, light_value                            # noqa: E402

PAGE_DIR = os.path.join(SPIKE, "pfpage")
TITLE = "JJP switch matrix"
_LOGD = jjpslot.log_dir()   # a rig slot's own files (PAD-2071)
GEOM_FILE = _LOGD + "/jjp_matrix_web.json"
GAME_PID_FILE = jjpslot.pid_file()
#: PAD-1956: the page's Stop emulator button leaves this; status.sh reports
#: it and the app's Emulate tab runs its own Stop (stop.sh clears it).
STOP_REQ_FILE = _LOGD + "/jjp_stop.req"
#: PAD-1959: its Restart game button leaves this one; the tab runs
#: restartgame.sh, which clears it and keeps RESTARTING_FILE while the game
#: boots again.  The window stays open through a restart.
RESTART_REQ_FILE = _LOGD + "/jjp_restart.req"
RESTARTING_FILE = _LOGD + "/jjp_restarting"
#: launch, drain and pause from the game controller helper (jjpjoy.py, PAD-2528)
PAD_PIPE = _LOGD + "/jjp_pad.pipe"
#: a request or a restart older than this is a dead one: the button comes back
RESTART_CAP_S = 90
# How often the page sends what changed.  30 a second or more, so lamp fades
# and chases on the inserts and cabinet lights look as smooth as on the
# machine (PAD-1973; it was 10).  Only what changed is sent.
TICK_S = 1.0 / 40
# How often the page looks for a newer read of the game's tables.
DEVICES_LOOK_S = 2.0
LED_POLL_S = jjpsw.LED_POLL_MS / 1000.0
RIP_MS = 40
#: no page connected for this long, and no window process left: the window is
#: gone, so this host goes too (the Tk window's process ended with its window)
IDLE_QUIT_S = 6.0
WIN_W, WIN_H = 1000, 980

#: The cabinet's own lights, by symbol: they are not on the playfield, so they
#: go in the cabinet column.  (section, label) in the column's order.
CAB_GROUPS = (
    ("topper", "Topper", re.compile(r"^lp_(?:le_)?topper")),
    ("backpanel", "Back panel", re.compile(r"^lp_backpanel")),
    ("buttons", "Cabinet buttons", re.compile(r"^lp_(?:bt_button|action_button|start_button)")),
    ("l_rail", "Left rail", re.compile(r"^lp_l_rail")),
    ("r_rail", "Right rail", re.compile(r"^lp_r_rail")),
    ("cab", "Cabinet", re.compile(r"^lp_cab(?:_|$)")),
)

#: The Tk window's keysyms as the page's key codes (KeyboardEvent.code).
CODES = {"1": ("Digit1",), "5": ("Digit5",), "a": ("KeyA",), "d": ("KeyD",),
         "D": ("KeyD",), "Left": ("ArrowLeft",), "Right": ("ArrowRight",),
         "Up": ("ArrowUp",), "Down": ("ArrowDown",), "apostrophe": ("Quote",),
         "Return": ("Enter",), "KP_Enter": ("NumpadEnter",), "equal": ("Equal", "NumpadAdd"),
         "minus": ("Minus", "NumpadSubtract"), "BackSpace": ("Backspace",),
         "Escape": ("Escape",), "space": ("Space",), "f": ("KeyF",)}

#: The four menu buttons inside the coin door: JJP switch, then the look the
#: Stern panel gives the same button (appf.SERVICE).
SERVICE_SWITCHES = (("dswitch_cancel", "exit"), ("dswitch_minus", "down"),
                    ("dswitch_plus", "up"), ("dswitch_enter", "enter"))


def png_size(path):
    """(width, height) of a PNG, from its header (no imaging library)."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def sid(key):
    """The page's id for a switch: its frame address."""
    return "%d_%d" % key


def key_of(s):
    fb, mask = (int(v) for v in str(s).split("_"))
    return fb, mask


def cab_group(symbol):
    for name, _label, pat in CAB_GROUPS:
        if pat.match(symbol or ""):
            return name
    return None


def key_text(keysyms):
    return jjpsw.MatrixUI._key_label(keysyms)


def wsl_path_to_win(path):
    """The Windows spelling of a WSL path (\\\\wsl.localhost\\...), or None."""
    try:
        out = subprocess.run(["wslpath", "-w", path], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    p = out.stdout.decode("utf-8", "replace").strip()
    return p or None


def norm_path(p):
    """A Windows path (the app's audio_ctl.json) as WSL reaches it."""
    p = (p or "").strip()
    if len(p) > 1 and p[1] == ":":
        return "/mnt/" + p[0].lower() + p[2:].replace("\\", "/")
    return p


# Lamp names the game keeps as placeholders, with no light fitted behind them.
UNUSED_LAMP = re.compile(r"(^lp_unused|_unused_?\d*$)")


class Clock:
    """Tk's ``after`` for a process with no Tk: one timer thread, and every
    callback run under the app's lock, so the feeder, a click and the tick
    never write the switch block at the same time."""

    def __init__(self, lock):
        self.lock = lock
        self._q = []
        self._ids = itertools.count(1)
        self._dead = set()
        self._cv = threading.Condition()
        self._stop = False
        threading.Thread(target=self._run, daemon=True, name="jjppf-clock").start()

    def after(self, ms, fn):
        n = next(self._ids)
        with self._cv:
            heapq.heappush(self._q, (time.monotonic() + max(0, ms) / 1000.0, n, fn))
            self._cv.notify()
        return n

    def after_cancel(self, n):
        with self._cv:
            self._dead.add(n)

    def stop(self):
        with self._cv:
            self._stop = True
            self._cv.notify()

    def _run(self):
        while True:
            with self._cv:
                while not self._stop and (not self._q or self._q[0][0] > time.monotonic()):
                    self._cv.wait(None if not self._q else max(0.0, self._q[0][0] - time.monotonic()))
                if self._stop:
                    return
                _t, n, fn = heapq.heappop(self._q)
                if n in self._dead:
                    self._dead.discard(n)
                    continue
            try:
                with self.lock:
                    fn()
            except Exception as e:                          # noqa: BLE001
                print("jjppf: timer callback failed: %r" % (e,), flush=True)


class App:
    """What the Spike 2 page asks of its host (pfweb's four calls), for a JJP
    game, over the rig's shared switch block."""

    def __init__(self, devices, shm, pf_png=None, pulse_ms=120, ball_opts=None,
                 audio_ctl="", clock=None, lock=None, game_pid_file=GAME_PID_FILE,
                 stop_req=None, restart_req=None, restarting_file=RESTARTING_FILE,
                 pad_pipe=None):
        self.shm = shm
        self.stop_req, self._stopping = stop_req, False
        self.restart_req, self.restarting_file = restart_req, restarting_file
        for req in (stop_req, restart_req):
            if req:
                try:
                    os.remove(req)      # a last run's, never this one's
                except OSError:
                    pass
        self.pad_fd, self._pad_buf = self._open_pad_pipe(pad_pipe), b""
        self.ball_opts = dict(ball_opts or {})
        self.lock = lock or threading.RLock()
        self.clock = clock or Clock(self.lock)
        self.pulse_ms = pulse_ms
        self.audio_ctl = norm_path(audio_ctl)
        self.game_pid_file = game_pid_file
        self.host = None
        self.stopping = False
        self.paused = False
        self.note = []
        self._sent = {}
        self.calib = devices.get("calibration") or {}
        self.title = devices.get("title") or ""
        # PAD-1978: the PLAY & FILM section - the auto-player on this page's own
        # ball table, and the film the page records
        self.auto = None
        self._auto_text = ""
        self.film = pfplay.Film(self.title or "JJP", log=lambda m: print("jjppf: " + m, flush=True))

        # the switches, one per frame address (jjpsw.MatrixUI's rule)
        self.switches = {}
        for s in devices.get("switches", []):
            fb, mask = s.get("frame_byte"), s.get("frame_bit")
            if fb is None or not mask or fb >= jjpsw.FRAME_LEN:
                continue
            key = (fb, mask)
            prev = self.switches.get(key)
            score = (s.get("x") is not None, jjpsw._descriptive(s))
            if prev is None or score > (prev.get("x") is not None, jjpsw._descriptive(prev)):
                self.switches[key] = s
        shm.inverted = {key for key, s in self.switches.items()
                        if s.get("inverted") and not jjpsw.direct_byte(key[0])}

        # the picture, and what goes on it
        self.art = pf_png if pf_png and os.path.isfile(pf_png) else None
        self.size = png_size(self.art) if self.art else None
        self.field = bool(self.size)
        self._build_lamps(devices)
        self._led_pages = {}
        self._led_buf = b""
        self.coils = jjpsw.drawable_coils(devices.get("coils"))
        # PAD-1956: the cabinet's shaker motor, for the page's SHAKER panel.
        # It has no place on the playfield, so drawable_coils leaves it out.
        self.shaker = next((c for c in devices.get("coils") or []
                            if "shaker" in (c.get("symbol") or "").lower()
                            and c.get("frame_byte") is not None and c.get("frame_bit")
                            and c["frame_byte"] < jjpsw.FRAME_LEN), None)
        self._shk_on, self._shk_n, self._shk_last = None, 0, ""
        self._coil_rise, self._coil_fires, self._coil_flash = {}, {}, {}

        # the cabinet keys, the menu buttons, the coin door
        self.keybindings = jjpsw.MatrixUI._resolve_keymap(self)
        svc_keys = {"dswitch_cancel", "dswitch_minus", "dswitch_plus", "dswitch_enter"}
        looks = {row[0]: row[1:] for row in SERVICE}
        self.svc = []
        for sym, look in SERVICE_SWITCHES:
            k = self._find_switch((sym,))
            if k is not None:
                self.svc.append((k, looks[look]))
        self.door = self._find_switch(("dswitch_coin_door_open", "coin_door"))
        self.rows = []                  # {keys, label, cabinet, ks:[keysyms], sw:key}
        keyed = set()
        for keysyms, label, k in self.keybindings:
            if k is None:
                continue
            keyed.add(k)
            if (self.switches[k].get("symbol") or "") in svc_keys:
                continue
            self.rows.append({"keys": key_text(keysyms), "label": label,
                              "cabinet": True, "sw": k})
        # every switch the game uses that the picture has no place for: the Tk
        # window listed them all in its tree, and the page has no tree
        placed = {k for k, s in self.switches.items() if s.get("x") is not None}
        others = sorted((k for k, s in self.switches.items()
                         if jjpsw.in_use(s) and k not in keyed and k != self.door
                         and k not in {sk for sk, _l in self.svc}
                         and (k not in placed or not self.field)),
                        key=lambda k: (not jjpsw.direct_byte(k[0]), k))
        for k in others:
            s = self.switches[k]
            self.rows.append({"keys": "", "label": s.get("name") or s.get("symbol") or sid(k),
                              "cabinet": bool(jjpsw.direct_byte(k[0])), "sw": k})
        self.codes = {}                 # page key code -> ("switch", key) | ("ball", what)
        for keysyms, _label, k in self.keybindings:
            if k is None:
                continue
            for ks in keysyms:
                for c in CODES.get(ks, ()):
                    self.codes.setdefault(c, ("switch", k))
        for keysyms, _label, what in jjpsw.BALL_KEYS:
            for ks in keysyms:
                for c in CODES.get(ks, ()):
                    self.codes.setdefault(c, ("ball", what))
        self.codes.setdefault("KeyF", ("ball", "plunge"))
        self.codes.setdefault("Pause", ("pause", None))
        self.codes.setdefault("F9", ("pause", None))

        # live input state
        self.latched = set()
        self.held_ids = set()           # switches the mouse holds
        self.ripping = {}               # key -> timer id
        self._held = {}                 # key -> [down at, release timer]
        self.key_down_codes = {}        # page code -> switch key
        self.row_hit = set()
        self.feeder = None
        with self.lock:
            self._start_balls(devices)
            self._start_steel(devices)

    # ---- the model jjpsw.MatrixUI has, reused -------------------------------
    _find_switch = jjpsw.MatrixUI._find_switch
    led_rgb = jjpsw.MatrixUI.led_rgb

    def _ball_log(self, msg):
        sys.stdout.write("[ball] %s\n" % msg)
        sys.stdout.flush()
        self._say(msg)

    def _say(self, text):
        self.note = (self.note + [text])[-3:]

    def _start_balls(self, devices):
        """The machine at rest: the frame idle, the coin door shut, a full
        trough, and the feeder answering the eject coil (MatrixUI._start_balls)."""
        if devices.get("cabinet_only"):
            self.feeder = jjpball.Feeder(
                self.shm, self.switches, [], after=self.clock.after,
                log=self._ball_log, now=time.monotonic, board=jjpsw.BOARD_IO,
                **self._ball_opts(devices))
            self._ball_log("cabinet switches only, for the boot menu - the "
                           "playfield opens once the game is up")
            return
        self.shm.idle()
        self.latched.clear()
        if self.door is not None:
            self.shm.set_switch(self.door[0], self.door[1], True)
            self.latched.add(self.door)
        self.feeder = jjpball.Feeder(
            self.shm, self.switches, devices.get("coils") or [],
            after=self.clock.after, log=self._ball_log, now=time.monotonic,
            board=jjpsw.BOARD_IO, **self._ball_opts(devices))
        for key in self.feeder.seat_trough():
            self.latched.add(key)
        for line in self.feeder.describe():
            self._ball_log(line)
        self._ball_log(self.feeder.settings())

    #: PAD-1975: does this page's own ball table press switches?  A page that only watches a
    #: scripted run (the play-through's pfview) sets it False.
    BALLS_PRESS = True

    def _start_steel(self, devices):
        """The balls drawn on the picture: a play-through driver's (its plan file) while one
        runs, else this page's own, following its feeder, from the title's route file."""
        self.plan_reader = ballpath.PlanReader(ballpath.JJP_PLAN)
        self.table = None
        if self.field and not devices.get("cabinet_only"):
            try:
                self.table = ballpath.jjp_table(devices, self.shm, self.feeder, jjpsw.BOARD_IO,
                                                log=self._ball_log,
                                                watch_only=not self.BALLS_PRESS)
            except (OSError, ValueError, KeyError) as e:
                self._ball_log("route file unreadable: %s" % e)
        self.page_balls = ballpath.PageBalls(self.plan_reader, self.table)
        if self.table is not None:
            self._ball_log("ball routes: %s" % os.path.basename(self.table.path))

    def _steel(self):
        """{"b": balls, "f": flippers up, "spec"?: what to draw them with} or None."""
        return self.page_balls.frame()

    def _ball_opts(self, devices):
        return dict(self.ball_opts)

    def accumulate_leds(self):
        if self.shm.led_write_total():
            jjpsw.MatrixUI._accumulate_leds(self)

    def lamp_value(self, i):
        buf = self._led_buf
        rgb = self.led_rgb(i, buf) if buf else (0, 0, 0)
        v = light_value(rgb)
        if v:
            v[4] = self.lamp_r
        return v

    def tick_coils(self):
        for i, c in enumerate(self.coils):
            fb, mask = c["frame_byte"], c["frame_bit"]
            now = self.shm.out_rise(jjpsw.BOARD_IO, fb, mask.bit_length() - 1)
            was = self._coil_rise.get(i)
            self._coil_rise[i] = now
            if was is not None and now != was:
                self._coil_fires[i] = self._coil_fires.get(i, 0) + ((now - was) & 0xff)
                self._coil_flash[i] = jjpsw.COIL_FLASH_TICKS
            elif self._coil_flash.get(i):
                self._coil_flash[i] -= 1

    def tick_shaker(self, now=None):
        c = self.shaker
        if c is None:
            return
        now = time.monotonic() if now is None else now
        on = bool(self.shm.out_frame(jjpsw.BOARD_IO)[c["frame_byte"]] & c["frame_bit"])
        if on and self._shk_on is None:
            self._shk_on = now
            self._shk_n += 1
            self._shk_last = time.strftime("%H:%M:%S")
        elif not on:
            self._shk_on = None

    def _shaker_dyn(self, now=None):
        """[power, ms left, ms on, shakes this run, last] for the SHAKER panel.
        The JJP board switches the motor on and off: power is full or none, and
        how long a shake will last is not known (-1)."""
        now = time.monotonic() if now is None else now
        on = self._shk_on is not None
        return [255 if on else 0, -1, int((now - self._shk_on) * 1000) if on else 0,
                self._shk_n, self._shk_last]

    # ---- the snapshot ---------------------------------------------------------
    def _audio(self):
        if not self.audio_ctl:
            return None
        try:
            with open(self.audio_ctl, encoding="utf-8") as f:
                d = json.load(f)
            return {"gain": max(0.0, min(1.0, float(d.get("gain", 1.0)))),
                    "muted": bool(d.get("muted", False))}
        except (OSError, ValueError, TypeError, AttributeError):
            return {"gain": 1.0, "muted": False}

    def _run(self):
        r = {"paused": self.paused, "audio": self._audio()}
        if self.stop_req:
            r.update(stop=True, stopping=self._stopping)
        if self.restart_req:
            r.update(restart=True, restarting=self._restarting())
        return r

    def _restarting(self):
        """Restart game in flight: asked and not yet taken by the app, or the
        game booting again (restartgame.sh's mark), and not older than
        RESTART_CAP_S."""
        now = time.time()
        for path in (self.restart_req, self.restarting_file):
            try:
                if path and now - os.stat(path).st_mtime < RESTART_CAP_S:
                    return True
            except OSError:
                pass
        return False

    def ask_restart(self):
        """The Restart game button: ask the app to boot the game again."""
        if not self.restart_req:
            return False
        try:
            with open(self.restart_req, "w") as f:
                f.write("%d\n" % os.getpid())
        except OSError as e:
            self._say("Restart game: cannot ask the app (%s)" % e)
            return False
        return True

    def ask_stop(self):
        """The Stop emulator button: ask the app to stop the run."""
        if not self.stop_req:
            return False
        try:
            with open(self.stop_req, "w") as f:
                f.write("%d\n" % os.getpid())
        except OSError as e:
            self._say("Stop: cannot ask the app (%s)" % e)
            return False
        self._stopping = True
        return True

    def _closed(self, key):
        return bool(self.shm.get_switch(*key))

    def _sw_dyn(self):
        return {sid(k): 1 for k in self.switches if self._closed(k)}

    def _fx(self):
        return {str(i): self.lamp_value(i) for i in self.on_pf}

    def _cab_dyn(self):
        out = {}
        for ids in self.cab.values():
            for i in ids:
                v = self.lamp_value(i)
                out[str(i)] = v[:4] if v else None
        return out

    def _coil_dyn(self):
        return {str(i): 1 for i in range(len(self.coils)) if self._coil_flash.get(i)}

    def _lit(self):
        buf = self._led_buf
        return sum(1 for i in range(len(self.lamps)) if buf and any(self.led_rgb(i, buf)))

    def _info(self):
        src = ((self.calib.get("x") or {}).get("squared_from")
               or (self.calib.get("y") or {}).get("squared_from") or "")
        return [["Switches", str(sum(1 for s in self.switches.values() if jjpsw.in_use(s))),
                 "%d on the picture" % len([1 for s in self.switches.values()
                                            if s.get("x") is not None]) if self.field else "no picture"],
                ["Lamps", str(len(self.lamps)),
                 "%d on the picture, %d in the cabinet" % (
                     len(self.on_pf), sum(len(v) for v in self.cab.values()))],
                ["Coils", str(len(self.coils)), "flash when the game fires them"],
                ["Lamp places", "fitted" if self.calib.get("ok") else "none",
                 "scale from the picture" if src == "picture" else ""]]

    def _live(self):
        rd, wr, pid = self.shm.counters()
        return [["Game", str(pid or "-"), "reading the switches" if rd else "not reading yet"],
                ["Switches made", str(len(self._sw_dyn())), ""],
                ["Lamps lit", str(self._lit()), "" if self.shm.led_write_total()
                 else "the LED boards are not written yet"]]

    def _status(self):
        rd, _wr, pid = self.shm.counters()
        bits = [self.title or "JJP",
                ("game running" if rd else "game starting") if pid else "no game yet",
                "%d lamps lit" % self._lit()]
        if self.paused:
            bits.append("PAUSED")
        return "  ·  ".join(b for b in bits if b)

    def _trough_flags(self):
        f = self.feeder
        if f is None or not len(f.trough):
            return []
        return list(f.trough.flags(f.is_closed))

    def _panel_spec(self):
        flags = self._trough_flags()
        return {
            "rows": [{"keys": r["keys"], "label": r["label"], "cabinet": r["cabinet"],
                      "na": False, "click": i} for i, r in enumerate(self.rows)],
            "svc": [{"label": look[0], "sub": look[1], "glyph": look[2], "fill": look[3],
                     "ring": look[4], "subfg": look[5], "keys": look[7], "id": sid(k)}
                    for k, look in self.svc],
            "clear": None,
            "door": "C" if self.door else None,
            "trough_keys": "%s = plunge   D = drain" % jjpsw.ball_key_label(
                self.keybindings, "plunge"),
            "balls": {"pos": [str(i + 1) for i in range(len(flags))]} if flags else None,
            "disc": None}

    def _panel_dyn(self):
        f = self.feeder
        flags = self._trough_flags()
        rows = [[i in self.row_hit or r["sw"] in self.held_ids, "", self._closed(r["sw"])]
                for i, r in enumerate(self.rows)]
        return {"rows": rows,
                "svc": [self._closed(k) for k, _l in self.svc],
                "door": self._closed(self.door) if self.door else None,
                "ball": f.status() if f else "",
                "drain": bool(f and (f.in_play() or f.lane_made())),
                "dots": {"flags": flags, "text": "in the trough"},
                "note": list(self.note)}

    def _cab_spec(self):
        sections = []
        labels = {name: label for name, label, _p in CAB_GROUPS}

        def by_x(ids):
            # a strip in its own order first (a Collector's Edition Godfather's
            # topper front strip), then the single lights, left to right
            return sorted(ids, key=lambda i: ("_strip_" not in (self.lamps[i].get("symbol") or ""),
                                              self.lamps[i].get("x_in") or 0, i))

        def bottom_up(ids):
            return sorted(ids, key=lambda i: (-(self.lamps[i].get("y_in") or 0), i))
        for name in ("topper", "backpanel", "buttons"):
            ids = self.cab.get(name)
            if ids:
                sections.append({"key": name, "label": labels[name], "where": "%d lights" % len(ids),
                                 "row": [str(i) for i in by_x(ids)]})
        cab = self.cab.get("cab") or []
        left = [i for i in cab if (self.lamps[i].get("x_in") or 0) < 10]
        right = [i for i in cab if i not in set(left)]
        bars = [b for b in (bottom_up(left), bottom_up(self.cab.get("l_rail") or []),
                            bottom_up(self.cab.get("r_rail") or []), bottom_up(right)) if b]
        if bars:
            n = sum(len(b) for b in bars)
            sections.append({"key": "sides", "label": "Rails and cabinet sides",
                             "where": "%d lights, bottom to top" % n,
                             "bars": [[str(i) for i in b] for b in bars]})
        return {"w": 130, "sections": sections} if sections else None

    def _view(self):
        if self.field:
            w, h = self.size
            v = {"base": [w, h], "art": True, "photo": True, "look": "drawing",
                 "coils": [[str(i), c["x"], c["y"], str(i)] for i, c in enumerate(self.coils)],
                 "fixtures": [[str(i), self.lamps[i]["px"], self.lamps[i]["py"]] for i in self.on_pf],
                 "switches": [[sid(k), s["x"], s["y"], sid(k)] for k, s in sorted(self.switches.items())
                              if s.get("x") is not None and s.get("y") is not None],
                 "trough": None, "info": self._info()}
            if self.shaker is not None:
                v["shaker"] = {"addr": self.shaker.get("symbol") or "shaker"}
            spec = self.page_balls.spec()
            if spec is not None:
                v["balls"] = spec
            cab = self._cab_spec()
            if cab:
                v["cab"] = cab
            return v
        return {"bar": "%s - no playfield picture yet: every switch" % (self.title or "JJP"),
                "grid": {"blocks": []},
                "entries": [{"id": sid(k), "name": s.get("name") or s.get("symbol") or sid(k),
                             "tip": self._switch_tip(k), "live": True}
                            for k, s in sorted(self.switches.items()) if jjpsw.in_use(s)],
                "trough": None, "info": self._info()}

    def _dyn(self):
        if not self.field:
            return {"grid": {}, "sw": self._sw_dyn()}
        d = {"fx": self._fx(), "coil": self._coil_dyn(), "sw": self._sw_dyn()}
        if self.shaker is not None:
            d["shaker"] = self._shaker_dyn()
        steel = self._steel()
        if steel:
            d["balls"] = steel
        if self.cab:
            d["cab"] = self._cab_dyn()
        return d

    def state(self, page):
        with self.lock:
            return {"title": TITLE, "rig": {}, "status": self._status(), "run": self._run(),
                    "savestates": False, "kind": "field" if self.field else "schematic",
                    "view": self._view(), "dyn": self._dyn(),
                    "panel": {"spec": self._panel_spec(), "dyn": self._panel_dyn()},
                    "live": self._live(), "play": self.play_dyn()}

    # ---- PLAY & FILM (PAD-1978) --------------------------------------------------
    def play_dyn(self):
        last = self.film.path if (self.film.path and not self.film.on) else ""
        return {"auto": getattr(self, "table", None) is not None and self.BALLS_PRESS,
                "on": self.auto is not None, "text": self._auto_text, "starts": False,
                "filming": self.film.on,
                "film": os.path.basename(last) if last else "",
                "films": os.path.dirname(last) if last else ""}

    def _play_said(self, text=None):
        if text is not None:
            self._auto_text = text
        if self.host:
            self.host.publish("play", self.play_dyn())

    def _auto_log(self, line):
        self._ball_log(line)
        text = pfplay.caption(line)
        if text:
            self._play_said(text)

    def auto_on(self, on):
        """Auto-play / Stop auto-play: the auto-player plays the balls the game serves until the
        game is over.  JJP needs credits, so a game is started by hand (the key panel's coin and
        Start); until then it waits."""
        if not on:
            if self.auto is not None:
                self._auto_end("Stopped")
            return True
        if self.auto is not None:
            return True
        if getattr(self, "table", None) is None or not self.BALLS_PRESS:
            self._play_said("No shots are written for this game yet")
            return False
        self.auto = autoplay.AutoPlayer(self.table, now=self.table.now, log=self._auto_log,
                                        wake=self._auto_wake)
        if self.auto.idle():
            self._auto_log("auto: waiting for a ball (start a game)")
        else:
            self._play_said("Auto-play on")
        return True

    def _action_key(self):
        """The Action / Launch / Fire button's switch, or None."""
        for word in ("action", "launch", "fire"):
            for k, sw in sorted(self.switches.items()):
                sym = (sw.get("symbol") or "").lower()
                if word in sym and "button" in sym:
                    return k
        return None

    def _auto_wake(self):
        """A tap of the Action button: the auto-player's, while no ball has come (a choice
        screen before a ball waits for it)."""
        k = self._action_key()
        if k is None:
            return False
        self.key_down(k)
        self.key_up(k)
        return True

    def _auto_end(self, text=None):
        ap, self.auto = self.auto, None
        if ap is not None:
            self._ball_log("auto: %s" % ap.summary())
            self._play_said(text or "Done: %d shots, %d missed" % (ap.shots, ap.misses))

    def _auto_tick(self):
        if self.auto is None:
            return
        if self.plan_reader.mtime:          # a play-through driver has the balls now
            self._auto_end("Stopped: a play-through took the balls")
            return
        self.auto.tick()
        if self.auto.game_over():
            self._auto_end()

    def film_call(self, op, *a):
        if op == "begin":
            name = self.film.begin(a[0] if a else "")
            self._play_said()
            return name
        if op == "chunk":
            return self.film.chunk(a[0], a[1])
        if op == "end":
            path = self.film.end()
            self._play_said()
            return path
        if op == "cancel":
            self.film.cancel()
            self._play_said()
            return True
        if op == "show":
            return pfplay.reveal(self.film.path)
        raise ValueError("film: no such step %s" % op)

    # ---- tips --------------------------------------------------------------------
    def _switch_tip(self, key):
        s = self.switches.get(key)
        if not s:
            return ""
        fb, mask = key
        num = jjpsw._matrix_num(fb, mask)
        what = "#%d" % num if num else jjpsw._category(fb)
        return ("%s  (switch %s, %s%s)\nhold to make it; hold the right button to rip it"
                % (s.get("name") or s.get("symbol") or "", what,
                   "closed" if self._closed(key) else "open",
                   ", an inverted opto" if s.get("inverted") else ""))

    def _lamp_tip(self, i):
        l = self.lamps[i]
        buf = self._led_buf
        r, g, b = self.led_rgb(i, buf) if buf else (0, 0, 0)
        pct = round(max(r, g, b) * 100 / 255)
        return "%s\nLED %s  %s" % (l.get("name") or l.get("symbol") or "", l.get("index", i),
                                   "off" if not pct else "rgb(%d, %d, %d)  %d%%" % (r, g, b, pct))

    def _coil_tip(self, i):
        c = self.coils[i]
        return "%s\n%s ms pulse, fired %d times since this window opened" % (
            c.get("name") or c.get("symbol") or "", c.get("pulse_ms", "?"),
            self._coil_fires.get(i, 0))

    # ---- input -------------------------------------------------------------------
    def _set(self, key, on):
        self.shm.set_switch(key[0], key[1], bool(on))
        if not on:
            self.latched.discard(key)

    def key_down(self, key):
        """A key or button down: the switch closes and stays closed until
        key_up (two held flipper keys are both closed, PAD-1948)."""
        held = self._held.get(key)
        if held is not None:
            if held[1] is not None:
                self.clock.after_cancel(held[1])
                held[1] = None
            return
        self.shm.set_switch(key[0], key[1], True)
        self.latched.discard(key)
        self._held[key] = [time.monotonic(), None]

    def key_up(self, key):
        """Up again: a quick tap still closes the switch for pulse_ms, as a
        click does on the machine's own timing."""
        held = self._held.get(key)
        if held is None or held[1] is not None:
            return
        left = self.pulse_ms - int((time.monotonic() - held[0]) * 1000)
        held[1] = self.clock.after(max(jjpsw.KEY_UP_SETTLE_MS, left), lambda: self._key_open(key))

    def _key_open(self, key):
        if self._held.pop(key, None) is not None and key not in self.latched:
            self.shm.set_switch(key[0], key[1], False)

    def toggle(self, key):
        now = not self._closed(key)
        self.shm.set_switch(key[0], key[1], now)
        (self.latched.add if now else self.latched.discard)(key)

    def all_open(self):
        jjpsw.MatrixUI.all_open(self)

    def _rip(self, key, on):
        t = self.ripping.pop(key, None)
        if t is not None:
            self.clock.after_cancel(t)
        if not on:
            self._set(key, False)
            return

        def flip():
            self.toggle(key)
            self.ripping[key] = self.clock.after(RIP_MS, flip)
        flip()

    def ball(self, what):
        if what == "reset":
            self.all_open()
            self._say("every ball back in the trough")
        elif self.table is not None and what in ("plunge", "drain"):
            getattr(self.table, what)()
        elif self.feeder is not None and what in ("plunge", "drain"):
            getattr(self.feeder, what)()

    def key(self, code, down):
        act = self.codes.get(code)
        if act is None:
            return False
        kind, what = act
        if kind == "switch":
            if down:
                self.key_down_codes[code] = what
                self.key_down(what)
            else:
                self.key_up(self.key_down_codes.pop(code, what))
            for i, r in enumerate(self.rows):
                if r["sw"] == what:
                    (self.row_hit.add if down else self.row_hit.discard)(i)
        elif down and kind == "ball":
            self.ball(what)
        elif down and kind == "pause":
            self.set_pause(not self.paused)
        return True

    def _game_pgid(self):
        try:
            with open(self.game_pid_file) as f:
                pid = int(f.read().strip())
            with open("/proc/%d/stat" % pid) as f:
                return int(f.read().rsplit(")", 1)[1].split()[2])
        except (OSError, ValueError, IndexError):
            return None

    def set_pause(self, on):
        """Freeze the game, and carry on from the same place: its process
        group stopped and continued, the way Spike 2's Pause holds QEMU."""
        pg = self._game_pgid()
        if pg is None:
            self._say("no game running to pause")
            on = False
        else:
            try:
                os.killpg(pg, signal.SIGSTOP if on else signal.SIGCONT)
            except OSError as e:
                self._say("could not %s the game: %s" % ("pause" if on else "resume", e.strerror))
                return
        self.paused = bool(on)
        if self.host:
            self.host.publish("run", self._run())

    def _write_audio(self, gain=None, muted=None):
        if not self.audio_ctl:
            return
        cur = self._audio() or {"gain": 1.0, "muted": False}
        if gain is not None:
            cur["gain"] = gain
        if muted is not None:
            cur["muted"] = muted
        try:
            tmp = self.audio_ctl + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cur, f)
            os.replace(tmp, self.audio_ctl)
        except OSError:
            pass
        if self.host:
            self.host.publish("run", self._run())

    def api(self, m, args):
        with self.lock:
            return self._api(m, args)

    def _api(self, m, args):
        if m == "hold":
            k = key_of(args[0])
            if k in self.switches:
                self.held_ids.add(k)
                self.key_down(k)
            return True
        if m == "unhold":
            ids, self.held_ids = list(self.held_ids), set()
            for k in ids:
                self.key_up(k)
            return True
        if m == "rip":
            k = key_of(args[0])
            if k in self.switches:
                self._rip(k, bool(args[1]))
            return True
        if m == "row":
            i, down = int(args[0]), bool(args[1])
            if 0 <= i < len(self.rows):
                (self.row_hit.add if down else self.row_hit.discard)(i)
                (self.key_down if down else self.key_up)(self.rows[i]["sw"])
            return True
        if m == "svc":
            k = key_of(args[0])
            if k in self.switches:
                (self.key_down if args[1] else self.key_up)(k)
            return True
        if m == "door":
            if self.door:
                self.toggle(self.door)
                self._say("coin door %s" % ("shut" if self._closed(self.door) else "open"))
            return True
        if m == "ball":
            self.ball(args[0])
            return True
        if m == "key":
            return self.key(args[0], bool(args[2]))
        if m == "blur":
            for code in list(self.key_down_codes):
                self.key(code, False)
            for k in list(self.ripping):
                self._rip(k, False)
            return True
        if m == "auto":
            return self.auto_on(bool(args[0]) if args else True)
        if m == "film":
            return self.film_call(*args)
        if m == "stop":
            return self.ask_stop()
        if m == "restart":
            return self.ask_restart()
        if m == "pause":
            self.set_pause(not self.paused)
            return True
        if m == "volume":
            self._write_audio(gain=max(0.0, min(100.0, float(args[0]))) / 100.0)
            return True
        if m == "mute":
            self._write_audio(muted=bool(args[0]))
            return True
        if m == "tip":
            kind, k = args[0], args[1]
            try:
                if kind == "switch":
                    return self._switch_tip(key_of(k))
                if kind == "led":
                    return self._lamp_tip(int(k))
                if kind == "coil":
                    return self._coil_tip(int(k))
            except (ValueError, IndexError):
                return ""
            return ""
        if m == "geom":
            save_geom(args[1], args[2])
            return True
        return None

    def blob(self, key):
        return None

    def file(self, name):
        return self.art if name == "art" else None

    # ---- the live loop ---------------------------------------------------------------
    def frame(self):
        """What changed since the last frame, for the page."""
        f = {}
        sw = self._sw_dyn()
        prev = self._sent.get("sw", {})
        diff = {k: 1 for k in sw if k not in prev}
        diff.update({k: 0 for k in prev if k not in sw})
        if diff:
            f["sw"] = diff
        self._sent["sw"] = sw
        for name, cur in (("fx", self._fx() if self.field else {}),
                          ("cab", self._cab_dyn() if self.field and self.cab else {}),
                          ("coil", self._coil_dyn() if self.field else {})):
            prev = self._sent.get(name, {})
            d = {k: v for k, v in cur.items() if prev.get(k) != v}
            if name == "coil":
                d.update({k: 0 for k in prev if k not in cur})
            if d:
                f[name] = d
            self._sent[name] = cur
        for name, val in (("panel", self._panel_dyn()), ("status", self._status()),
                          ("live", self._live()),
                          ("balls", self._steel() if self.field else None),
                          ("shaker", self._shaker_dyn() if self.shaker is not None else None)):
            if val is None:
                continue
            if self._sent.get(name) != val:
                f[name] = val
                self._sent[name] = val
        run = self._run()
        if self._sent.get("run") != run:
            self._sent["run"] = run
            if self.host:
                self.host.publish("run", run)
        return f

    # ---- the game controller (jjpjoy.py) ---------------------------------------
    @staticmethod
    def _open_pad_pipe(path):
        """A named pipe the controller's helper writes: it can only be opened while this window reads it."""
        if not path:
            return None
        try:
            if os.path.lexists(path):
                os.remove(path)
            os.mkfifo(path)
            os.chmod(path, 0o666)
            return os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except (OSError, AttributeError) as e:
            print("jjppf: no controller pipe: %s" % e, flush=True)
            return None

    def pad_poll(self):
        if self.pad_fd is None:
            return
        try:
            self._pad_buf += os.read(self.pad_fd, 4096)
        except OSError:
            return                      # nothing said
        *lines, self._pad_buf = self._pad_buf.split(b"\n")
        for ln in lines:
            what = ln.decode("ascii", "replace").strip()
            if what in ("plunge", "drain"):
                self.ball(what)
            elif what in ("pause 0", "pause 1"):
                self.set_pause(what[-1] == "1")

    def tick(self):
        with self.lock:
            self.pad_poll()
            if self.field:
                self.tick_coils()
            self.tick_shaker()
            if self.feeder is not None:
                self.feeder.poll()
                self.latched = {k for k in self.latched if self._closed(k)}
            if self.table is not None and not self.plan_reader.mtime:
                self.table.poll()       # no driver running: this page's own balls
            self._auto_tick()
            return self.frame()

    def _build_lamps(self, devices):
        """Which lamps the page draws: on the photo, or in the cabinet column.

        A name the game keeps as a placeholder ("Not Used": on a Limited
        Edition Godfather, the Collector's Edition cabinet border and topper
        strip) has no light behind it and is left off (PAD-1973).  The names
        are the RUNNING model's: they change while the game comes up, so a
        newer read of the tables rebuilds this (PAD-1985, watch_devices)."""
        self.calib = devices.get("calibration") or self.calib
        cx = self.calib.get("x") if self.calib.get("ok") else None
        cy = self.calib.get("y") if self.calib.get("ok") else None
        self.lamps = []                 # every lamp the LED pages can light
        self.on_pf = []                 # indexes into self.lamps drawn on the photo
        self.cab = {}                   # section -> [indexes]
        self._lamp_names = self.lamp_names(devices)
        for l in devices.get("lamps") or []:
            l = dict(l)
            sym = l.get("symbol") or l.get("name") or ""
            group = cab_group(sym)
            if group and UNUSED_LAMP.search(sym):
                continue                # a placeholder (Godfather's lp_cab_unused_N): no light on the machine
            i = len(self.lamps)
            if group:
                self.lamps.append(l)
                self.cab.setdefault(group, []).append(i)
                continue
            if not l.get("placed") or not cx or not cy or not self.field:
                continue
            l["px"] = int(round(cx["scale"] * l["x_in"] + cx["offset"]))
            l["py"] = int(round(cy["scale"] * l["y_in"] + cy["offset"]))
            if not (0 <= l["px"] < self.size[0] and 0 <= l["py"] < self.size[1]):
                continue
            self.lamps.append(l)
            self.on_pf.append(i)
        self.lamp_r = round(max(3.0, min(7.0, 0.3 * cx["scale"])), 1) if cx else 5.5

    @staticmethod
    def lamp_names(devices):
        """The lamps a read of the tables has, by name: what tells a read of a
        different model (or a half-made one) from a read with new channels."""
        return frozenset((l.get("symbol") or l.get("name") or "")
                         for l in devices.get("lamps") or [])

    #: Fields a lamp record takes from its LED channel.
    ADDRESS_KEYS = ("channel", "board", "unit", "page", "page_id", "triplet",
                    "byte", "colour", "colour_bytes", "address")

    def refresh_channels(self, devices):
        """Take the lamps' LED channels from a newer read of the tables.

        Godfather gives its lamps their channels a while after the tables are
        first read, so the first read has none and the launcher reads them
        again (PAD-1973).  The lamps keep their places on the page; only where
        their colour is read from changes.
        """
        new = {(l.get("symbol") or l.get("name")): l
               for l in devices.get("lamps") or []}
        n = 0
        for lamp in self.lamps:
            l = new.get(lamp.get("symbol") or lamp.get("name"))
            if not l or l.get("channel") == lamp.get("channel"):
                continue
            for k in self.ADDRESS_KEYS:
                lamp.pop(k, None)
                if k in l:
                    lamp[k] = l[k]
            n += 1
        return n

    def watch_devices(self, now=None):
        """Re-read the tables file when it changes; True if lamps moved."""
        path = getattr(self, "devices_path", None)
        if not path:
            return False
        try:
            m = os.stat(path).st_mtime
        except OSError:
            return False
        if getattr(self, "_devices_mtime", None) in (None, m):
            self._devices_mtime = m
            return False
        self._devices_mtime = m
        try:
            with open(path) as f:
                devices = json.load(f)
        except (OSError, ValueError):
            return False
        with self.lock:
            switches, inverted = seed_rest.read_switches(devices)
            if switches and getattr(self, "shm", None) is not None:
                # PAD-2518: an input can turn from an inverted opto into a plain
                # switch too; read with the old polarity it would show as held
                self.shm.inverted = inverted
            names = getattr(self, "_lamp_names", None)
            if names is not None and App.lamp_names(devices) != names:
                # PAD-1985: the game renamed its lamps since the page was made
                # (Godfather fits its model's lights a while after its tables
                # are first readable): draw the lamps this read has
                self._build_lamps(devices)
                for k in ("fx", "cab"):
                    self._sent.pop(k, None)
                if self.host:
                    self.host.publish("layout")
                return True
            return bool(self.refresh_channels(devices))

    def led_loop(self):
        last_look = 0.0
        while not self.stopping:
            with self.lock:
                self.accumulate_leds()
            now = time.monotonic()
            if now - last_look >= DEVICES_LOOK_S:
                last_look = now
                self.watch_devices()
            time.sleep(LED_POLL_S)

    def poll(self):
        while not self.stopping:
            f = self.tick()
            if f and self.host:
                self.host.publish("frame", f)
            time.sleep(TICK_S)

    # ---- the game's own window takes the keys too (jjpkeys.py) -----------------
    def game_keys(self, display, as_user=None):
        """jjpkeys.py on the game's nested display: its presses act as this
        window's keys do (the Tk window's _spawn_game_keys)."""
        actions = jjpsw.game_key_actions(self.keybindings)
        names = list(actions)
        if not display or not names:
            return
        fails = 0
        while not self.stopping and fails < 3:
            cmd = [sys.executable, os.path.join(HERE, "jjpkeys.py"), "--display", display] + names
            if as_user and os.geteuid() == 0:
                cmd = ["sudo", "-u", as_user, "env", "DISPLAY=" + display] + cmd
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=sys.stdout)
            except OSError as e:
                print("[keys] cannot start jjpkeys.py: %s" % e, flush=True)
                return
            self._gk_proc = proc
            ready = False
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                ready = ready or line.startswith("ready")
                with self.lock:
                    self._game_key_line(actions, line)
            proc.wait()
            if self.stopping:
                return
            fails = 0 if ready else fails + 1
            time.sleep(3)
        print("[keys] the game window's keys are off: nothing answers on %s "
              "(this window's keys still work)" % display, flush=True)

    def _game_key_line(self, actions, line):
        parts = line.split()
        if len(parts) < 2 or parts[0] not in ("press", "release"):
            if parts and parts[0] == "ready":
                print("[keys] the game window takes the matrix keys too (%s)"
                      % " ".join(parts[1:]), flush=True)
            return
        act = actions.get(parts[1])
        if act is None:
            return
        kind, what = act
        if parts[0] == "release":
            if kind == "switch":
                self.key_up(what)
            return
        shift = len(parts) > 2 and parts[2].isdigit() and (int(parts[2]) & 1)
        if kind == "ball":
            self.ball(what)
        elif shift:
            self.toggle(what)
        else:
            self.key_down(what)

    def stop_game_keys(self):
        proc = getattr(self, "_gk_proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()


def load_geom():
    try:
        with open(GEOM_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_geom(x, y):
    try:
        with open(GEOM_FILE, "w", encoding="utf-8") as f:
            json.dump({"x": int(x), "y": int(y)}, f)
    except (OSError, TypeError, ValueError):
        pass


def win_window_cmd(win_python, url, geom):
    """The Windows process that shows the page: PAD's Python, pfweb --url."""
    pfweb_win = wsl_path_to_win(os.path.join(SPIKE, "pfweb.py"))
    if not win_python or not pfweb_win:
        return None
    cmd = [win_python, pfweb_win, "--url", url, "--title", TITLE,
           "--width", str(WIN_W), "--height", str(WIN_H)]
    if geom.get("x") is not None and geom.get("y") is not None:
        cmd += ["--x", str(geom["x"]), "--y", str(geom["y"])]
    return cmd


def main(argv=None):
    ap = argparse.ArgumentParser(description="JJP virtual playfield (the Spike 2 page)")
    ap.add_argument("--devices", default=jjpslot.devices_json())
    ap.add_argument("--pf", default=None, help="playfield PNG (pf_image.png)")
    ap.add_argument("--shm", default=jjpsw.DEFAULT_SHM)
    ap.add_argument("--pulse-ms", type=int, default=120)
    ap.add_argument("--flight-ms", type=int, default=jjpball.FLIGHT_MS)
    ap.add_argument("--min-gap-ms", type=int, default=jjpball.MIN_GAP_MS)
    ap.add_argument("--auto-drain-s", type=float, default=jjpball.AUTO_DRAIN_S)
    ap.add_argument("--game-display", default=None)
    ap.add_argument("--keys-user", default=None,
                    help="run the game-window key helper as this user")
    ap.add_argument("--win-python", default=os.environ.get("JJP_PF_WIN_PYTHON", ""),
                    help="Windows Python to show the window with (pfweb.py --url)")
    ap.add_argument("--audio-ctl", default=os.environ.get("PAD_AUDIO_CTL", ""))
    ap.add_argument("--url-file", default="", help="write the page's URL here")
    args = ap.parse_args(argv)

    if not os.path.exists(args.devices):
        print("jjppf: %s not found - run swdump.py against a running game first"
              % args.devices, file=sys.stderr)
        return 3
    with open(args.devices) as f:
        devices = json.load(f)
    shm = jjpsw.SwitchShm(args.shm)
    lock = threading.RLock()
    app = App(devices, shm, pf_png=args.pf, pulse_ms=args.pulse_ms,
              ball_opts={"flight_ms": args.flight_ms, "min_gap_ms": args.min_gap_ms,
                         "auto_drain_s": args.auto_drain_s},
              audio_ctl=args.audio_ctl, lock=lock, stop_req=STOP_REQ_FILE,
              restart_req=RESTART_REQ_FILE, pad_pipe=PAD_PIPE)
    app.devices_path = args.devices
    host = pfweb.WebHost(PAGE_DIR, app, title=TITLE)
    app.host = host
    host.start()
    url = host.url("main")
    print("jjppf: serving %s" % url.split("?")[0], flush=True)
    if args.url_file:
        with open(args.url_file, "w") as f:
            f.write(url + "\n")
    threading.Thread(target=app.led_loop, daemon=True, name="jjppf-led").start()
    threading.Thread(target=app.poll, daemon=True, name="jjppf-poll").start()
    if args.game_display:
        threading.Thread(target=app.game_keys, args=(args.game_display, args.keys_user),
                         daemon=True, name="jjppf-keys").start()

    done = threading.Event()

    def finish(*_a):
        done.set()
    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)

    def shut():
        app.stopping = True
        app.stop_game_keys()
        if app.paused:
            app.set_pause(False)
        host.publish("close")
        time.sleep(0.3)
        app.clock.stop()
        host.stop()

    geom = load_geom()
    cmd = win_window_cmd(args.win_python, url, geom)
    if cmd is None and os.environ.get("JJP_PF_HEADLESS") != "1":
        # no Windows Python: pfweb's own ladder, here
        spec = {"page": "main", "width": WIN_W, "height": WIN_H, "title": TITLE,
                "x": geom.get("x"), "y": geom.get("y"), "min_size": (720, 560)}
        threading.Thread(target=lambda: (done.wait(), host.quit()), daemon=True).start()
        host.run(spec, done.set)
        shut()
        return 0
    proc = None
    if cmd is not None:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        print("jjppf: window opening with %s" % args.win_python, flush=True)
    while not done.wait(0.5):
        gone = proc is None or proc.poll() is not None
        if gone and proc is not None and host.idle_for() > IDLE_QUIT_S:
            print("jjppf: the window closed", flush=True)
            break
    shut()
    return 0


if __name__ == "__main__":
    sys.exit(main())
