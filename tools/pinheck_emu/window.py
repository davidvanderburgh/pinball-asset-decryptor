"""The pinHeck game window: the DMD, the buttons, every switch, the sound (PAD-320).

    python -m tools.pinheck_emu.window <update.zip | GAME_Vnnn.PRG>
           [--audio-ctl FILE] [--mute] [--parent-pipe] [--x X --y Y]

A page in the app's own design (tools/pinheck_emu/page) in a native window,
hosted by the rig windows' web host (tools/spike2_emu/pfweb.py). The game
runs in this process on Windows Python (``machine.Machine``) - no WSL.

Sound goes out through ``sounddevice`` when this Python has it (PAD's own
Python gets it from Prerequisites, as the Stern window's does) and follows
the app's shared Volume / Mute file (``--audio-ctl``); ``--mute`` keeps it
silent whatever the file says. Without sounddevice the game runs silent and
the page says why.
"""
import argparse
import collections
import io
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))

import pfweb  # noqa: E402  (the rig windows' shared web host)

from tools.pinheck_emu import blockwatch  # noqa: E402
from tools.pinheck_emu.audio import RATE  # noqa: E402
from tools.pinheck_emu.board import CAB  # noqa: E402
from tools.pinheck_emu.machine import Machine  # noqa: E402

PAGE_DIR = os.path.join(HERE, "page")


class App:
    """pfweb's app: state(), api(), blob(), file()."""

    def __init__(self, path, audio_ctl="", mute=False, prg=None, play_log=False, project=None):
        self.plays = collections.deque(maxlen=400) if play_log else None     # PAD-2754: what it started, for tell_plays
        self.path = path
        self.prg = prg
        self.project = project
        self.audio_ctl = audio_ctl
        self.force_mute = mute
        self.host = None
        self.machine = None
        self.stream = None
        self.telling = False            # tell_coils is on
        self.sound_note = ""
        self.gain, self.muted = 1.0, mute
        self._frame_lock = threading.Lock()
        self._png = b""
        self.blocks = self.block_server = None
        self._boot()

    # ---- the game ------------------------------------------------------------
    def told(self, kind, path, loop):
        """The game started a sound, a song or a clip: said by tell_plays, so a full pipe never holds the game."""
        ev = {"s": round(time.time(), 3), "k": kind, "f": path}
        if loop:
            ev["loop"] = 1
        self.plays.append(ev)

    def _boot(self):
        self.machine = Machine(self.path, mute=True, prg=self.prg, project=self.project,
                               on_unpack=lambda: say("== Unpack =="))
        if self.project:                            # a power cycle boots the same card again
            self.path, self.project = self.machine.card, None
        if self.plays is not None:
            self.machine.sound.told = self.machine.av.told = self.told
        conf = blockwatch.wanted(self.prg)          # PAD-2392: a Try it whose blocks the Modes tab watches
        if conf:
            self.blocks = blockwatch.Blocks(self.machine, conf)
            if self.block_server is None:
                self.block_server = blockwatch.Server(conf, self.prg, lambda: self.blocks)
        self.machine.start()
        self._apply_volume()

    def power_cycle(self):
        old = self.machine
        old.stop()
        self._boot()
        return True

    # ---- sound -----------------------------------------------------------------
    def start_sound(self):
        if self.force_mute:
            self.sound_note = "Muted for this run."
            return
        try:
            import sounddevice as sd
        except Exception:                                   # noqa: BLE001
            self.sound_note = ("No sound: this Python has no sounddevice. Prerequisites, "
                               "Install / repair prerequisites, tick Stern Pinball.")
            return

        def callback(outdata, frames, _time, _status):
            m = self.machine
            outdata[:] = m.sound.mix(frames) if m else 0
        try:
            self.stream = sd.OutputStream(samplerate=RATE, channels=2, dtype="int16",
                                          blocksize=1024, callback=callback)
            self.stream.start()
        except Exception as e:                              # noqa: BLE001
            self.sound_note = "No sound: %s" % e

    def _apply_volume(self):
        m = self.machine
        if m is not None:
            m.sound.master = 0.0 if (self.muted or self.force_mute) else self.gain

    def poll_audio_ctl(self):
        while True:
            if self.audio_ctl:
                try:
                    with open(self.audio_ctl, encoding="utf-8") as f:
                        d = json.load(f)
                    self.gain = max(0.0, min(1.0, float(d.get("gain", 1.0))))
                    self.muted = bool(d.get("muted", False))
                except (OSError, ValueError, TypeError):
                    pass
            self._apply_volume()
            time.sleep(0.25)

    def _write_audio_ctl(self):
        if not self.audio_ctl:
            return
        try:
            tmp = self.audio_ctl + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"gain": self.gain, "muted": self.muted}, f)
            os.replace(tmp, self.audio_ctl)
        except OSError:
            pass

    # ---- pfweb ------------------------------------------------------------------
    def state(self, page):
        m = self.machine
        g = m.game or {}
        return {
            "title": m.title, "status": m.status(), "sound_note": self.sound_note,
            "gain": self.gain, "muted": self.muted or self.force_mute,
            "force_mute": self.force_mute,
            "has_launch": g.get("launch") is not None,
            "hand_plunger": bool(g.get("manual_plunger")) or g.get("launch") is None,
            "roles": {str(n): r for n, r in self._roles().items()},
            "cab": sorted(k for k in CAB if k != "door"),
            "gi_names": {str(k): v for k, v in g.get("gi", {}).items()},
            "servo_names": {str(k): v for k, v in g.get("servos", {}).items()},
        }

    def _roles(self):
        g = self.machine.game or {}
        roles = {}
        for n in g.get("trough", ()):
            roles[n] = "trough"
        if g.get("shooter") is not None:
            roles[g["shooter"]] = "shooter"
        return roles

    def api(self, m, a):
        mach = self.machine
        if m == "press":
            mach.press(_sw(a[0]))
        elif m == "release":
            mach.release(_sw(a[0]))
        elif m == "tap":
            mach.tap(_sw(a[0]))
        elif m == "plunge":
            mach.plunge()
        elif m == "drain":
            mach.drain()
        elif m == "pause":
            mach.paused = bool(a[0])
        elif m == "rewind":
            mach.rewind()
        elif m == "power":
            return self.power_cycle()
        elif m == "serial":
            mach.serial(str(a[0]))
        elif m == "volume":
            self.gain = max(0.0, min(1.0, float(a[0])))
            self._write_audio_ctl()
            self._apply_volume()
        elif m == "mute":
            self.muted = bool(a[0])
            self._write_audio_ctl()
            self._apply_volume()
        elif m == "status":
            return mach.status()
        return True

    def blob(self, key):
        if key.startswith("dmd"):
            img = self.machine.frame()
            buf = io.BytesIO()
            img.save(buf, "PNG", compress_level=1)
            return buf.getvalue(), "image/png"
        return None

    def file(self, name):
        return None


def _sw(v):
    return int(v) if str(v).isdigit() else str(v)


def say(line):
    """A step of the start, for the app's Emulate tab (PAD-2414)."""
    try:
        print(line, flush=True)
    except (OSError, ValueError, AttributeError):           # nobody is reading
        pass


def say_ready(app):
    """The game is up once its display shows a picture."""
    while app.machine.frame().getbbox() is None:
        time.sleep(0.2)
    say("== Ready ==")


def run_script(app, script):
    """--script: press things at emulated times (see main)."""
    steps = []
    for item in script.split(","):
        name, _, when = item.strip().partition("@")
        at, _, hold = when.partition(":")
        steps.append((float(at), name, float(hold or 0.15)))
    for at, name, hold in sorted(steps):
        while app.machine.status()["seconds"] < at:
            time.sleep(0.05)
        m = app.machine
        if name == "power":                 # times after it count from the new boot
            app.power_cycle()
        elif name == "plunge":
            m.plunge()
        elif name == "drain":
            m.drain()
        else:
            sw = _sw(name)
            m.press(sw)
            time.sleep(hold)
            m.release(sw)


def pad_line(app, line):
    """One line of the app's game controller (webui/gamepad_inapp.py, PAD-2528): ``pad sw <switch> <0|1>``,
    ``pad launch``, ``pad drain``, ``pad pause``, ``pad watch``."""
    word, m = line.split(), app.machine
    if word[:1] != ["pad"] or len(word) < 2:
        return
    what = word[1]
    if what == "sw" and len(word) == 4:
        (m.press if word[3] == "1" else m.release)(_sw(word[2]))
    elif what == "launch":
        if (m.game or {}).get("launch") is not None:
            m.tap("launch", 1000)       # the game's own button; a short tap can fall between two of its looks
        else:
            m.plunge()
    elif what == "drain":
        m.drain()
    elif what == "pause":
        m.paused = not m.paused
    elif what == "rewind":
        m.rewind()
    elif what == "watch":
        m.hits.clear()
        if not app.telling:
            app.telling = True
            threading.Thread(target=tell_coils, args=(app,), daemon=True, name="pad-coils").start()


def tell_coils(app):
    """Say each coil that fires, for the controller's rumble."""
    while True:
        try:
            while True:
                say("pad coil " + app.machine.hits.popleft())
        except IndexError:
            time.sleep(0.01)


def tell_plays(app):
    """Say each start and each pause, for the app's Sound and video log (PAD-2754)."""
    paused = False
    while True:
        while app.plays:
            say("pad play " + json.dumps(app.plays.popleft()))
        if app.machine.paused != paused:
            paused = app.machine.paused
            say("pad play " + json.dumps({"s": round(time.time(), 3), "paused": paused}))
        time.sleep(0.03)


def watch_parent(app, host):
    """Do what the app writes down its pipe, and close when it closes (its Stop)."""
    try:
        for line in iter(sys.stdin.readline, ""):
            pad_line(app, line)
    except (OSError, ValueError):
        pass
    host.quit()


def main(argv=None):
    ap = argparse.ArgumentParser(description="pinHeck game window")
    ap.add_argument("game", help="the update zip, a PRG, or an unpacked card folder")
    ap.add_argument("--audio-ctl", default="", help="the app's audio_ctl.json (Volume / Mute)")
    ap.add_argument("--prg", help="run this game program on the update's card instead of its own "
                                  "(the Modes tab's Try it: the modes PRG, PAD-1422)")
    ap.add_argument("--project", help="the open project's changes, as the app made them: played over the update's card")
    ap.add_argument("--play-log", action="store_true", help="say each sound, song and clip the game starts")
    ap.add_argument("--mute", action="store_true", help="no sound, whatever the volume says")
    ap.add_argument("--parent-pipe", action="store_true",
                    help="close the window when stdin closes (the app's Stop)")
    ap.add_argument("--x", type=int)
    ap.add_argument("--y", type=int)
    ap.add_argument("--script", default="",
                    help="timed presses for tests and proof shots: comma-separated "
                         "name@seconds[:hold], e.g. coin@14,start@15,launch@19:1.2,"
                         "plunge@20,8@22,drain@25 (a number is a playfield switch; "
                         "power@6 power-cycles, and later times count from that boot)")
    ap.add_argument("--headless", type=float, default=0,
                    help="no window: run this many seconds and print the status (tests)")
    args = ap.parse_args(argv)
    app = App(args.game, args.audio_ctl, args.mute, args.prg, args.play_log, args.project)
    if args.play_log:
        threading.Thread(target=tell_plays, args=(app,), daemon=True, name="pinheck-plays").start()
    say("== Game ==")
    threading.Thread(target=say_ready, args=(app,), daemon=True, name="pinheck-ready").start()
    threading.Thread(target=app.poll_audio_ctl, daemon=True, name="pinheck-vol").start()
    if args.script:
        threading.Thread(target=run_script, args=(app, args.script), daemon=True,
                         name="pinheck-script").start()
    if args.headless:
        time.sleep(args.headless)
        print(json.dumps({k: v for k, v in app.state("main")["status"].items() if k != "uart"}))
        app.machine.stop()
        return 0
    app.start_sound()
    host = pfweb.WebHost(PAGE_DIR, app, title="%s - PAD" % app.machine.title)
    app.host = host
    host.start()
    if args.parent_pipe:
        threading.Thread(target=watch_parent, args=(app, host), daemon=True,
                         name="pinheck-parent").start()
    spec = {"page": "main", "width": 1180, "height": 900, "title": "%s - PAD" % app.machine.title,
            "x": args.x, "y": args.y, "min_size": (760, 560)}

    def on_close():
        app.machine.stop()
        if app.stream is not None:
            try:
                app.stream.stop()
            except Exception:                               # noqa: BLE001
                pass
        host.stop()
    host.run(spec, on_close)
    return 0


if __name__ == "__main__":
    sys.exit(main())
