#!/usr/bin/env python3
"""clipcap.py - keeps the picture, the sound and the lights of one stretch of a replay (PAD-2469).

    clipcap.py --out DIR --state FILE --from MS --to MS [--ctl FILE] SCREEN SOUND LAMPS

It runs beside a replay's feeder and reads the feeder's state file, so it knows where in the recorded game the replay
is. With --ctl it asks the feeder to go fast up to a few seconds before the stretch. It records from LEAD_MS before the
stretch to TAIL_MS after it, and then ends the replay.

It records at normal speed, or with --speed K at K times that (PAD-2709; PAD-2803 on every rig). Everything is kept by
the game's own clock then: a K times shorter wait, the same video. --block is the run's control block: the switch block
on Spike 2, the game-speed block (../replay/replayclock.py) everywhere else. Pace or DrawnPace watches whether the game
keeps up. Before the stretch a game that does not is slowed down; one that falls behind inside it ends the recording
with exit code BEHIND, for the caller to make it again at normal speed.

    SCREEN  --ring DIR        padglhost's ring directory (Spike 2 and Spike 3): glstream.req, see padglhost.c
            --x11 DISPLAY     an X display (JJP, Spooky), --x11-size WxH, --netns PID to look from inside one
    SOUND   --pcm FILE        raw s16le the game writes as it plays, --pcm-fmt FILE "<rate> <channels>" (or "48000 2")
    LAMPS   --stage TITLE     playfield.py's lamps and positions (PAD_ROOT / PAD_TABLES / PAD_SLOT say whose)
            --lamps MODULE    another rig's: a module here with open_lamps() -> the same shape (see StageLamps)

What it leaves in DIR, for core/game_clip.py, every time in seconds since the first picture:
    clip_screen.mkv   the picture, no sound: CLIP_FPS a second at most, each frame at its own time
    clip_sound.wav    the sound, starting with the first picture
    clip_lamps.bin    every tick: float32 time, then r g b alpha radius (u8, radius in 1/8) per lamp
    clip_lamps.json   {"base": [w, h], "lamps": [[x, y], ...], "names": [...], "art": file or null}
    clip.json         {"fps", "w", "h", "marks": [[time, game ms], ...], "from", "to", "ok", "why"}
and while it works, for the app to show (PAD-2763), the newest picture of the game, EYE_FPS a second:
    clip_live.png     on the way to the stretch, from padglhost (Spike 2 and Spike 3)
    clip_live.jpg     in the stretch, and all the time from an X display
"""
import glob
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
CLIP_FPS = 30
JUMP_MS = 5000      # the fast part ends this long before the stretch, so the game has settled
LEAD_MS = 1500      # recorded before the stretch and after it: the cut itself is made later, to the frame
TAIL_MS = 1500
#: at speed: the fast part ends this long before the stretch, for Pace to look at the game first
JUMP_FAST_MS = 14000
#: the game goes at its own pace this long after it came up: it is still loading its sounds, which takes as long at any
#: speed, and a callout it asks for before they are in is silent
SETTLE_MS = 15000
#: how much of the game Pace looks at at once, s, and the share of late pictures that says the game is behind: before
#: the stretch, where going slower costs nothing yet, and inside it, where it costs the whole recording
LOOK_S, LATE_BEFORE, LATE_INSIDE = 3.0, 0.25, 0.60
#: the games draw 15 pictures a second of their own time, and one that draws clearly fewer is behind however few of them
#: were late: (pictures a second, over at least this many seconds). A scene being loaded is a lull of a few seconds only.
SLOW_BEFORE, SLOW_INSIDE = (12.0, 6.0), (11.5, 20.0)
BEHIND = 7
#: the other rigs (DrawnPace) are measured against themselves. A video shows at most CLIP_FPS pictures a second, so a game
#: that draws ENOUGH keeps up, and so does one that draws SHARE of what it drew at normal speed just before. STILL: a
#: screen that hardly moves (or is still loading) at normal speed, which is nothing to measure by. BEFORE, INSIDE: over how
#: many seconds of the game it has to be behind
ENOUGH, SHARE, STILL = 28.0, 0.9, 5.0
BEFORE_S, INSIDE_S = 6.0, 20.0
#: and the share of a video's pictures that has to be taken off the screen in time
GRABBED = 0.85
#: the fast part ends this long before the stretch there: the look at normal speed comes first
JUMP_LOOK_MS = 30000
#: a game whose main loop passes are further apart than this, ms of its own time, sees its switches late
#: (replayclock.GAP_MS, and room for one that is just eased)
GAP_LATE_MS = 100
#: the live picture the app shows while this works (PAD-2763): how many a second of real time, and how wide
EYE_FPS, EYE_WIDE = 5, 480
EYES = ("clip_live.png", "clip_live.jpg")
#: sound further from its time than this is moved: a game that wrote nothing for a while, or a burst
SOUND_SLIP_S = 0.12


def say(text):
    print("[clip] %s" % text, flush=True)


def read_state(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class GameClock:
    """Where in the recorded game the replay is, from the feeder's state file. Between two looks, and after the
    feeder's last switch, the game runs on at the speed last seen."""

    def __init__(self, path):
        self.path, self.last, self.marks = path, None, []

    def look(self):
        s = read_state(self.path)
        if s and s.get("mono") is not None and (self.last is None or s["mono"] != self.last["mono"]):
            self.last = s
            if not s.get("done"):
                self.marks.append((s["mono"], s["at"], s.get("speed", 1.0)))
        return self.last

    def at(self, mono):
        s = self.last
        if s is None:
            return None
        speed = 0.0 if s.get("paused") else s.get("speed", 1.0)
        return s["at"] + (mono - s["mono"]) * 1000.0 * speed


def eye_output(out, per_second):
    """ffmpeg's arguments for the live picture: one file, always a whole one, *per_second* of the input's own time.
    Put before them: what turns the input the right way up."""
    return ["-q:v", "5", "-f", "image2", "-update", "1", "-atomic_writing", "1", os.path.join(out, "clip_live.jpg")], \
        "fps=%g,%%sscale=%d:-2:flags=area" % (per_second, EYE_WIDE)


class RingEye:
    """The live picture on the way to the stretch: the renderer's own small one, asked for again and again. In the
    stretch RingScreen's encoder makes it. Nothing here may stop a video: no answer is no picture."""

    def __init__(self, ring, out):
        self.req, self.png = os.path.join(ring, "glthumb.req"), os.path.join(ring, "glthumb.png")
        self.out, self.next = os.path.join(out, EYES[0]), 0.0
        self.seen = self._stamp()           # one may be left of an earlier run

    def _stamp(self):
        try:
            return os.stat(self.png).st_mtime_ns
        except OSError:
            return None

    def tick(self):
        now = time.monotonic()
        if now < self.next:
            return
        self.next = now + 1.0 / EYE_FPS
        try:
            stamp = self._stamp()
            if stamp not in (None, self.seen):
                self.seen = stamp
                shutil.copyfile(self.png, self.out + ".tmp")
                os.replace(self.out + ".tmp", self.out)
            if not os.path.exists(self.req):
                with open(self.req, "w"):
                    pass
                os.chmod(self.req, 0o666)
        except OSError:
            pass

    def recording(self):
        """The stretch begins."""
        try:
            os.unlink(self.req)
        except OSError:
            pass

    stop = recording


class X11Eye:
    """The live picture of an X display, by an encoder of its own from start to end: a second output on the one that
    records would change what that says of its progress, which the picture's start is read from."""

    def __init__(self, display, size, out, netns=None):
        to, graph = eye_output(out, EYE_FPS)
        cmd = ["ffmpeg", "-v", "quiet", "-y", "-f", "x11grab", "-draw_mouse", "0", "-framerate", str(EYE_FPS),
               "-video_size", "%dx%d" % size, "-i", display, "-vf", graph % "", "-threads", "1"] + to
        if netns:
            cmd = ["nsenter", "-t", str(netns), "-n"] + cmd
        self.cmd, self.enc, self.next = cmd, None, 0.0
        self.tick()

    def tick(self):
        """Start it, and again every two seconds while the display is not there yet."""
        now = time.monotonic()
        if now < self.next or (self.enc is not None and self.enc.poll() is None):
            return
        self.next = now + 2.0
        try:
            self.enc = subprocess.Popen(self.cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        except OSError:
            self.enc = None

    def recording(self):
        """The stretch begins: nothing changes here."""

    def stop(self):
        if self.enc is not None and self.enc.poll() is None:
            self.enc.kill()
            self.enc.wait()


class RingScreen:
    """The renderer's own picture, down a FIFO to the encoder."""

    def __init__(self, ring, out, speed=1.0):
        self.ring, self.out, self.speed = ring, os.path.join(out, "clip_screen.mkv"), speed
        self.req = os.path.join(ring, "glstream.req")
        self.info = os.path.join(ring, "glstream.json")
        self.fifo = os.path.join(ring, "glstream.fifo")
        self.t0 = self.size = self.enc = None

    def start(self):
        for p in (self.fifo, self.info, self.req):
            if os.path.lexists(p):
                os.unlink(p)
        os.mkfifo(self.fifo)
        os.chmod(self.fifo, 0o666)          # the renderer may be the desktop user, this root
        with open(self.req + ".new", "w") as f:
            f.write("%s %d%s\n" % (self.fifo, CLIP_FPS, " %g" % self.speed if self.speed != 1 else ""))
        os.chmod(self.req + ".new", 0o644)
        os.replace(self.req + ".new", self.req)
        i = self._info(10, lambda i: True)
        if i is None:
            raise RuntimeError("the game's renderer did not start sending its picture")
        self.size = (i["w"], i["h"])
        eye, graph = eye_output(os.path.dirname(self.out), EYE_FPS / self.speed)        # its time is the game's
        self.enc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "%dx%d" % self.size,
             "-r", str(CLIP_FPS), "-i", self.fifo, "-vf", "vflip,crop=trunc(iw/2)*2:trunc(ih/2)*2",
             "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p", self.out,
             "-vf", graph % "vflip,"] + eye,
            stdin=subprocess.DEVNULL)
        i = self._info(10, lambda i: i["t0"] > 0)
        if i is None:
            raise RuntimeError("the picture never reached the encoder")
        self.t0 = i["t0"]

    def _info(self, secs, good):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            i = read_state(self.info)
            if i and good(i):
                return i
            time.sleep(0.02)
        return None

    def stop(self):
        for p in (self.req,):
            if os.path.exists(p):
                os.unlink(p)
        if self.enc is not None:
            try:
                self.enc.wait(20)
            except subprocess.TimeoutExpired:
                self.enc.terminate()
                self.enc.wait()
        if os.path.exists(self.fifo):
            os.unlink(self.fifo)


class X11Screen:
    """A hidden game's own X display. At speed it is looked at so many times more often, and each picture gets the
    game's time."""

    def __init__(self, display, size, out, netns=None, speed=1.0):
        self.display, self.size, self.netns, self.speed = display, size, netns, speed
        self.frames = 0             # pictures taken so far
        self.out, self.t0, self.enc = os.path.join(out, "clip_screen.mkv"), None, None
        self.log = os.path.join(out, "clip_screen.log")

    def start(self):
        # vfr: a frame that could not be taken is left out, for game_clip.py to fill. Filled in here (cfr), a busy PC
        # had more to encode the further it was behind, and the picture ended seconds before the sound (PAD-2376)
        cmd = ["ffmpeg", "-v", "error", "-progress", "pipe:1", "-stats_period", "0.1", "-y",
               "-f", "x11grab", "-draw_mouse", "0", "-framerate", "%g" % (CLIP_FPS * self.speed),
               "-video_size", "%dx%d" % self.size, "-i", self.display,
               "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2" + (",setpts=PTS*%g" % self.speed if self.speed != 1 else ""),
               "-fps_mode", "vfr",
               "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "14",
               "-pix_fmt", "yuv420p", self.out]
        if self.netns:
            cmd = ["nsenter", "-t", str(self.netns), "-n"] + cmd
        self.enc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=open(self.log, "w"), text=True)
        seen = []

        def follow():
            for line in self.enc.stdout:
                k, _, v = line.strip().partition("=")
                if k == "frame":
                    self.frames = int(v) if v.isdigit() else 0
                elif k == "out_time_us" and self.frames and not seen and v.lstrip("-").isdigit():
                    seen.append(time.monotonic() - max(0, int(v)) / 1e6 / self.speed)   # the last frame's own time
        threading.Thread(target=follow, daemon=True).start()
        end = time.monotonic() + 15
        while not seen and self.enc.poll() is None and time.monotonic() < end:
            time.sleep(0.005)
        if not seen:
            raise RuntimeError("the game's display could not be recorded")
        self.t0 = seen[0]

    def stop(self):
        if self.enc is not None and self.enc.poll() is None:
            self.enc.send_signal(signal.SIGINT)
            try:
                self.enc.wait(20)
            except subprocess.TimeoutExpired:
                self.enc.kill()
                self.enc.wait()


class PcmSound:
    """The raw file a game's sound goes to as it plays. Its length over time says when each part was played. A *path*
    with a * names one file a sound card (Spike 3): the one that took the most sound in the stretch is the game's."""

    def __init__(self, path, fmt):
        self.path, self.fmt, self.files = path, fmt, {}

    @property
    def ticks(self):
        return max(self.files.values(), key=lambda t: t[-1][1] - t[0][1], default=[])

    def tick(self, mono):
        for p in glob.glob(self.path) if "*" in self.path else [self.path]:
            try:
                if p != self.fmt:
                    self.files.setdefault(p, []).append((mono, os.path.getsize(p)))
            except OSError:
                pass

    def rate(self):
        text = self.fmt
        if os.path.exists(text):
            with open(text) as f:
                text = f.read()
        a = text.split()
        return int(a[0]), int(a[1])

    def save(self, t0, secs, out):
        """The *secs* from *t0* on as a wav. False with no sound to keep."""
        ticks = [t for t in self.ticks if t0 - 1 <= t[0] <= t0 + secs + 1]
        if len(ticks) < 2 or ticks[-1][1] == ticks[0][1]:
            return False
        try:
            rate, ch = self.rate()
        except (OSError, ValueError, IndexError):
            say("nothing says what the game's sound is (%s), so the video has none" % self.fmt)
            return False
        data = lay_sound(ticks, t0, secs, rate, ch, self._read)
        with wave.open(out, "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data)
        return True

    def _read(self, a, b):
        with open(next(p for p, t in self.files.items() if t is self.ticks), "rb") as f:
            f.seek(a)
            return f.read(b - a)


def lay_sound(ticks, t0, secs, rate, ch, read):
    """The sound file's bytes on the picture's clock. *ticks* are (time, file size); the file is copied through in one
    piece as long as it keeps time, and placed anew only where it slips by more than SOUND_SLIP_S."""
    frame = 2 * ch
    out = bytearray(int(secs * rate) * frame)
    # one steady run: the size line's own offset, so a buffer's worth of jitter in one look does not matter
    i = 0
    while i < len(ticks) - 1:
        base = ticks[i][1] / frame - ticks[i][0] * rate     # file frame at time 0, by this look
        lo = hi = base
        j = i + 1
        while j < len(ticks):
            b = ticks[j][1] / frame - ticks[j][0] * rate
            if max(hi, b) - min(lo, b) > 2 * SOUND_SLIP_S * rate:
                break
            lo, hi = min(lo, b), max(hi, b)
            j += 1
        mid = (lo + hi) / 2
        a, b = ticks[i][1] // frame, ticks[j - 1][1] // frame
        if b > a:
            at = int(round(a - mid - t0 * rate))            # where file frame a goes in the output
            data = read(a * frame, b * frame)
            if at < 0:
                data, at = data[-at * frame:], 0
            room = len(out) - at * frame
            if room > 0 and data:
                data = data[:room]
                out[at * frame:at * frame + len(data)] = data
        i = max(j - 1, i + 1)
    return bytes(out)


class StageLamps:
    """The virtual playfield's own lamps, worked out as its window does, with no window."""

    def __init__(self, title):
        argv, sys.argv = sys.argv, [sys.argv[0], title]
        sys.path.insert(0, HERE)
        try:
            import playfield
        finally:
            sys.argv = argv
        self.pf, self.field = playfield, None
        if playfield.layout_is_usable():
            self.field = playfield.Field(None)

    def layout(self):
        if self.field is None:
            return None
        f = self.field
        return {"base": list(f.base), "art": f.art, "names": [F["name"] for F in f.fixtures],
                "lamps": [[round(F["x"], 2), round(F["y"], 2)] for F in f.fixtures],
                "radius": self.pf.LED_R, "glow": self.pf.LED_GLOW_R}

    def tick(self, speed=1.0):
        """[(r, g, b, alpha, radius), ...] now, or None before the first light. A light fades by the game's clock."""
        f, now = self.field, time.perf_counter() * speed
        raw, d = f.read_leds()
        f.last = d
        if d is None:
            return None
        f._take_fades(d, now)
        f.draw_fixtures(d, now)
        f.animate_fixtures(now, {})
        return [F["vis"] for F in f.fixtures]


def pack_lamps(t, vis):
    b = bytearray(struct.pack("<f", t))
    for r, g, bl, a, rad in vis:
        b += bytes((min(255, max(0, int(r))), min(255, max(0, int(g))), min(255, max(0, int(bl))),
                    min(255, max(0, int(round(a * 255)))), min(255, max(0, int(round(rad * 8))))))
    return bytes(b)


class Pace:
    """Whether the game keeps up at the speed asked for: its pictures come on its own clock while a video is recorded,
    and the shim counts the late ones (padsw.h, film)."""

    def __init__(self, block):
        sys.path.insert(0, HERE)
        import padsw
        self.padsw, self.m = padsw, padsw.open_block(block)
        self.total = [0, 0]
        if self.m is None:
            raise RuntimeError("no switch block at %s" % block)
        self.film(False)

    def film(self, on):
        self.padsw.set_film(self.m, on)
        self.fresh()
        self.looks, self.run = [], 0

    def slow(self, least, secs):
        """Whether the game drew fewer than *least* pictures a second over its last *secs* seconds. Never before that
        much was played since filming began or the speed changed."""
        n = t = 0
        for a, b in reversed(self.looks):
            n, t = n + a, t + b
            if t >= secs:
                return n / t < least
        return False

    def fresh(self):
        self.was, self.since = self.padsw.film_counts(self.m), time.monotonic()

    def late(self, speed):
        """The share of late pictures over the last LOOK_S of the game, None until that much was played."""
        if (time.monotonic() - self.since) * speed < LOOK_S:
            return None
        now = self.padsw.film_counts(self.m)
        n, late = ((a - b) & 0xFFFFFFFF for a, b in zip(now, self.was))
        played = (time.monotonic() - self.since) * speed
        self.rate = n / played
        self.looks.append((n, played))
        self.fresh()
        self.total = [self.total[0] + n, self.total[1] + late]
        return late / n if n else 1.0

    wants_base = False              # the shim counts the late ones: nothing to compare with

    def behind(self, speed, inside=False, _grabbed=None):
        """Look again: whether the game is behind. None when too little was played to say."""
        late = self.late(speed)
        if late is None:
            return None
        say("at %gx: %.1f pictures a second, %.0f%% late" % (speed, self.rate, late * 100))
        if not inside:
            return late > LATE_BEFORE or self.slow(*SLOW_BEFORE)
        self.run = self.run + 1 if late > LATE_INSIDE else 0
        return self.run >= 3 or self.slow(*SLOW_INSIDE)

    def said(self, info):
        info["pictures"], info["late"] = self.total
        say("%d pictures drawn, %d of them late" % tuple(self.total))


class DrawnPace:
    """Whether a game keeps up on a rig that cannot tell which pictures were late (PAD-2803): by how many it draws for a
    second of its own time. *count* says how many it has drawn, *gap* how far apart its main loop's passes are, in ms of
    its own time (0 = it does not say)."""

    def __init__(self, count, gap=lambda: 0):
        self.count, self.gap = count, gap
        self.base = None                    # pictures a second at normal speed
        self.prev = None                    # the look before, at normal speed
        self.rest = False                   # the next look is not counted: the game is catching up
        self.kept = False                   # it has been seen to keep up at this speed
        self.total = [0, 0]
        self.looks, self.taken = [], 0
        self.drawn = self.count()           # cannot be told: now, not in the stretch
        self.fresh()

    wants_base = True

    def film(self, _on):
        self.looks = []
        self.taken = 0
        self.fresh()

    def fresh(self):
        self.was, self.since = self._now(), time.monotonic()

    def _now(self):
        """The pictures so far; the last number known when the screen is gone, which the recorder notices by itself."""
        try:
            self.drawn = self.count()
        except (OSError, struct.error):
            pass
        return self.drawn

    def learn(self):
        """Look at the game at normal speed. True when it is known: it moves, and no longer draws more every look, as
        one does that has just come out of the fast part."""
        played = time.monotonic() - self.since
        if played < LOOK_S:
            return False
        rate = (self._now() - self.was) / played
        if rate >= STILL:
            self.base = rate
        known = rate >= STILL and self.prev is not None and rate <= 1.2 * self.prev
        self.prev = rate
        self.fresh()
        return known

    def short(self, rate):
        """Whether *rate* says the game is behind. However few: a game that is starved of time may draw next to nothing,
        and a scene that stands still and is taken for one costs only time."""
        return rate < min(ENOUGH, SHARE * self.base)

    def behind(self, speed, inside=False, grabbed=None):
        """Look again: whether the game is behind. None when too little was played to say. *grabbed*: the pictures the
        recorder has taken off the screen so far."""
        played = (time.monotonic() - self.since) * speed
        if played < LOOK_S:
            return None
        if self.rest:
            self.rest = False
            self.fresh()
            return None
        n, gap = self._now() - self.was, self.gap()
        took = None if grabbed is None else grabbed - self.taken
        self.taken = grabbed or 0
        self.looks.append((n, played, gap > GAP_LATE_MS, took))
        self.fresh()
        rate = n / played
        short = self.short(rate)
        self.kept = self.kept or not short
        self.total = [self.total[0] + n, self.total[1] + (n if short else 0)]
        say("at %gx: %.1f pictures a second (%.1f at normal speed)%s" % (
            speed, rate, self.base, ", %d ms between two looks at its switches" % gap if gap > GAP_LATE_MS else ""))
        if not inside and rate < 0.5 * min(ENOUGH, SHARE * self.base):
            return True                     # nowhere near: no need to look twice
        secs, t, back = INSIDE_S if inside else BEFORE_S, 0.0, []
        for look in reversed(self.looks):
            back.append(look)
            t += look[1]
            if t >= secs:
                break
        else:
            return False                    # not long enough yet
        if inside:                          # a scene that stands still for a moment is no reason to start over
            slow = sum(self.short(k[0] / k[1]) for k in back) * 3 > len(back)
        else:
            slow = self.short(sum(k[0] for k in back) / t)
        if slow or sum(k[2] for k in back) * 2 > len(back):
            return True
        if took is None or sum(k[3] or 0 for k in back) / t >= GRABBED * CLIP_FPS:
            return False
        say("at %gx: only %.1f pictures a second were taken off the screen" % (speed, sum(k[3] or 0 for k in back) / t))
        return True

    def said(self, info):
        info["pictures"], info["normal"] = self.total[0], round(self.base, 1)
        say("%d pictures drawn" % self.total[0])


def ring_count(ring):
    """The pictures the renderer has shown of the game's main screen (padgl.h main_shown), from its ring's header."""
    path = os.path.join(ring, "padgl.ring")

    def count():
        with open(path, "rb") as f:
            f.seek(128)
            return struct.unpack("<Q", f.read(8))[0]
    return count


def open_pace(argv, opt):
    """The judge of this rig's game: Spike 2's own, or by what is drawn."""
    block = opt("--block")
    with open(block, "rb") as f:
        speedy = f.read(4) == struct.pack("<I", 0x50533353)         # replayclock.MAGIC
    if not speedy:
        return Pace(block)
    sys.path.insert(0, os.path.join(HERE, "..", "replay"))
    import replayclock
    if "--ring" in argv:
        return DrawnPace(ring_count(opt("--ring")))
    import xdamage
    return DrawnPace(xdamage.Damage(opt("--x11"), opt("--netns")).count, replayclock.Block(block).gap)


def sure_speed(speed, fell, kept):
    """The speed to film at now that the part starts. *kept*: the game was seen to keep up at *speed*; *fell*: it fell
    behind at a higher one. A part right at the start leaves no time to see either: 2x then. One that fell behind and was
    not seen to recover goes at normal speed, because starting over would cost far more."""
    return speed if kept else 1.0 if fell else min(speed, 2.0)


def ask(ctl, line):
    if ctl:
        with open(ctl, "a") as f:
            f.write(line + "\n")


def main(argv):
    def opt(name, conv=str, default=None):
        return conv(argv[argv.index(name) + 1]) if name in argv else default
    out, ctl = opt("--out"), opt("--ctl")
    lo, hi = opt("--from", int), opt("--to", int)
    os.makedirs(out, exist_ok=True)
    clock = GameClock(opt("--state"))
    for n in ("clip.json", "clip_screen.mkv", "clip_sound.wav", "clip_lamps.bin", "clip_lamps.json") + EYES:
        if os.path.exists(os.path.join(out, n)):
            os.unlink(os.path.join(out, n))
    speed, pace, ended = opt("--speed", float, 1.0), None, []
    if speed != 1:
        try:
            pace = open_pace(argv, opt)
        except Exception as e:                               # noqa: BLE001 - normal speed needs none of it
            say("recording at normal speed: %s" % e)
            speed = 1.0
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *a: ended.append(1))

    info = {"fps": CLIP_FPS, "from": lo, "to": hi, "ok": False, "why": ""}

    if "--ring" in argv:
        eye = RingEye(opt("--ring"), out)
    else:
        x11_size = tuple(int(n) for n in opt("--x11-size").split("x"))
        eye = X11Eye(opt("--x11"), x11_size, out, opt("--netns"))

    def finish(why="", code=1):
        eye.stop()
        info["why"], info["ok"], info["speed"] = why, not why, speed
        if pace:
            pace.film(False)
        tmp = os.path.join(out, "clip.json.tmp")
        with open(tmp, "w") as f:
            json.dump(info, f)
        os.replace(tmp, os.path.join(out, "clip.json"))
        say(why or "recorded")
        ask(ctl, "stop")
        return code if why else 0

    # the playfield takes seconds to work out: before the stretch, not in it
    lamps = layout = None
    try:
        if "--stage" in argv:
            lamps = StageLamps(opt("--stage"))
        elif "--lamps" in argv:
            where, name = os.path.split(opt("--lamps"))         # a module, here or in another rig's folder
            sys.path.insert(0, where or HERE)
            lamps = __import__(name).open_lamps()
        layout = lamps.layout() if lamps else None
    except Exception as e:                                   # noqa: BLE001 - a video without lights beats none
        say("no lights in this one: %s: %s" % (type(e).__name__, e))
        lamps = None

    # -- up to the stretch
    asked, fast, looking, fell = False, False, False, False
    jumps = landed = watched = ready = False        # DrawnPace's look at normal speed
    jump_ms = JUMP_MS if speed == 1 else JUMP_LOOK_MS if pace.wants_base else JUMP_FAST_MS
    while True:
        if ended:
            return finish("stopped before the part to record")
        eye.tick()
        s = clock.look()
        if s:
            if s.get("done") and clock.at(time.monotonic()) < lo - LEAD_MS and s.get("stopped"):
                return finish("the replay ended before the part to record")
            # not before the game has started: a coin or a menu's Start on the way there is read at normal speed only
            go = min((s.get("start") or s["first"] - 60500) + 500, lo - LEAD_MS - 2500)
            if not asked and ctl and s["at"] >= go:
                asked = True
                if "--jump" in argv and s["at"] < lo - jump_ms - 3000:
                    jumps = True
                    ask(ctl, "jump %d" % (lo - jump_ms))
                    say("playing up to the part to record")
            if pace and pace.wants_base and not fast:
                # how much it draws at normal speed: on the way, and once more as the jump has landed
                landed = landed or s.get("jump") is not None
                if s.get("jump") is not None or s.get("speed", 1.0) != 1 or s.get("paused"):
                    watched = False
                elif not watched:
                    watched, pace.prev = True, None
                    pace.fresh()
                elif pace.learn():
                    ready = asked and (landed or not jumps)
            late_now = clock.at(time.monotonic()) >= lo - LEAD_MS - 2000
            if asked and not fast and s["at"] >= min(SETTLE_MS, lo - LEAD_MS - 2000) and (
                    not (pace and pace.wants_base) or ready or late_now):
                fast = True
                if pace and pace.wants_base and pace.base is None:
                    say("recording at normal speed: its picture hardly moved before this part, so there is nothing to measure by")
                    speed, pace = 1.0, None
                if speed != 1:
                    if pace.wants_base:
                        ask(ctl, "steady")                  # the feeder's own easing off: this judges it instead
                    ask(ctl, "speed %g" % speed)            # during the jump: taken up when it lands
            if (fast or speed == 1) and s.get("jump") is None and s.get("speed", 1.0) == speed and not s.get("paused"):
                if clock.at(time.monotonic()) >= lo - LEAD_MS:
                    k = sure_speed(speed, fell, pace.kept) if pace and pace.wants_base else speed
                    if k == speed:
                        break
                    speed = k
                    say("not seen to keep up before this part: going on at %gx" % speed)
                    ask(ctl, "speed %g" % speed)
                    continue
                if pace and not looking:
                    looking = True
                    pace.film(True)
                    pace.rest = True                        # it has only just changed its speed
                if pace and speed > 1 and pace.behind(speed):
                    fell = True
                    speed = max(1.0, speed / 2)
                    say("this PC does not keep up: going on at %gx" % speed)
                    ask(ctl, "speed %g" % speed)
                    pace.film(True)
                    pace.rest, pace.kept = True, False
        time.sleep(0.02)

    # -- the stretch
    eye.recording()
    if hasattr(lamps, "relist"):            # a rig that only knows the lights its game has set so far (PAD-2376)
        layout = lamps.relist()
    if "--ring" in argv:
        screen = RingScreen(opt("--ring"), out, speed)
    else:
        screen = X11Screen(opt("--x11"), x11_size, out, opt("--netns"), speed)
    sound = PcmSound(opt("--pcm"), opt("--pcm-fmt", str, "48000 2")) if "--pcm" in argv else None
    if pace:
        pace.film(True)
        pace.total = [0, 0]

    def rec(mono=None):
        """The recording's clock: seconds of the game, from the same zero as time.monotonic()."""
        return (time.monotonic() if mono is None else mono) * speed
    if sound:
        sound.tick(rec())
    try:
        screen.start()
    except (RuntimeError, OSError) as e:
        screen.stop()
        return finish(str(e))
    t0 = rec(screen.t0)
    if pace and pace.wants_base:
        pace.film(True)
        pace.taken = getattr(screen, "frames", 0)
    say("recording" + (" at %gx" % speed if speed != 1 else ""))
    blob = open(os.path.join(out, "clip_lamps.bin"), "wb") if layout else None
    marks0, n, why, code = len(clock.marks), 0, "", 1
    if clock.last:
        clock.marks.append((time.monotonic(), clock.at(time.monotonic()), 1.0))
    while True:
        now = time.monotonic()
        s = clock.look()
        if ended:
            why = "stopped while recording"
            break
        if screen.enc.poll() is not None:
            why = "the picture stopped"
            break
        if clock.at(now) >= hi + TAIL_MS:
            break
        if pace and pace.behind(speed, True, getattr(screen, "frames", None)) and speed != 1:
            why, code = "this PC did not keep up at %gx" % speed, BEHIND
            break
        if blob:
            vis = lamps.tick(speed) if speed != 1 else lamps.tick()
            if vis is not None:
                blob.write(pack_lamps(rec(now) - t0, vis))
        if sound:
            sound.tick(rec(now))
        n += 1
        wait = (t0 + n / CLIP_FPS - rec()) / speed
        if wait > 0:
            time.sleep(wait)
        else:
            n = int((rec() - t0) * CLIP_FPS)        # behind: the next tick, not a burst
    clock.marks.append((time.monotonic(), clock.at(time.monotonic()), 1.0))
    secs = rec() - t0
    screen.stop()
    if pace:
        pace.said(info)
    if blob:
        blob.close()
        art = layout.get("art")
        if art and os.path.exists(art):
            shutil.copyfile(art, os.path.join(out, "clip_art.png"))
        layout["art"] = "clip_art.png" if art and os.path.exists(art) else None
        with open(os.path.join(out, "clip_lamps.json"), "w") as f:
            json.dump(layout, f)
    if sound:
        info["sound"] = sound.save(t0, secs, os.path.join(out, "clip_sound.wav"))
        if not info["sound"]:
            say("the game wrote no sound")
    info.update(w=screen.size[0], h=screen.size[1], secs=round(secs, 3),
                marks=[[round(rec(m) - t0, 3), int(a)] for m, a, _k in clock.marks[marks0:]])
    return finish(why, code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
