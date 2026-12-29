# -*- coding: utf-8 -*-
"""padlights_proc.py - PAD-2529: room lights on the Python games (Rick and Morty, Alice Cooper, American Pinball's
P-ROC titles, The Big Lebowski), for Python 2.7 and 3.

The rules, the numbers and the log's words are tools/spike2_emu/modes/sdk/room_lights.h's (read its header first): a
light is told what is WANTED now, never what happened; there is no queue; what a WLED light showed is read before the
first look and put back at the game's end.  scorefeed.cfg's lines, which core/room_lights.py writes:

    light <n> wled|post <url>          look <n> <moment> <ms> <JSON>          jackpot sound <name>

room, a line by itself, says each moment in the log as "room: <moment>", with lights or none (PAD-2616).

The game's thread only notes what goes on (game, over, tick, jackpot, tilt): each light has a thread of its own for
the network, so one that does not answer holds up neither the game nor the other lights.

padmodes_proc.py makes one Lights (make) and calls it; padmodes_dp.py joins the game's sounds its own way."""
import json
import os
import re
import socket
import threading
import time
import traceback

LIGHTS, SOUNDS = 4, 256
WAIT = 1.5                      # a connection, and an answer
LATE = 1.5                      # a flash that could not start by then is not shown
FLASH_MIN = 0.5
GIVE_UP = 600.0                 # a light that never answers after a game
JACKPOT_GAP = 0.4               # one jackpot plays several sounds
MB_ON, MB_OFF = 0.5, 0.3        # two balls or more for this long; fewer for this long
ANSWER_MAX = 16384
MOMENTS = ("over", "playing", "multiball", "jackpot", "tilt", "normal", "save")
FLASH = ("jackpot", "tilt")
KEEP = ("id", "on", "frz", "bri", "col", "fx", "sx", "ix", "pal")
_URL = re.compile(r"^http://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(/[^\s]*)?$")
_clock = getattr(time, "monotonic", None) or time.time     # Python 2 has only the wall clock


class Light(object):
    """One light: what it is set to show, and what it showed before the game."""

    def __init__(self, no, wled, host, port, path):
        self.no, self.wled, self.host, self.port, self.path = no, wled, host, port, path
        self.looks = {}                 # moment -> (seconds, [body, the other half of a pulse])
        self.need_save = self.saved = self.touched = self.preset_due = False
        self.save_bad = 0
        self.on, self.bri, self.preset, self.segs = True, 128, 0, [{"id": 0}]
        self.shows, self.was = "over", "over"          # shows None: not known, a look is on its way
        self.phase, self.phase_at = 0, 0.0
        self.shot_seq, self.shot_until = 0, 0.0
        self.taken = self.lost = self.fails = 0
        self.down, self.slowest, self.over_at = False, 0.0, 0.0

    # ------------------------------------------------------------------ what it is sent
    def body(self, text):
        """*text* with @on, @bri, @seg and @each(...) as the light showed them before the game; None: not usable."""
        seg = json.dumps(self.segs, separators=(",", ":"))
        out, i = [], 0
        while i < len(text):
            if text[i] != "@":
                out.append(text[i])
                i += 1
            elif text.startswith("@on", i):
                out.append("true" if self.on else "false")
                i += 3
            elif text.startswith("@bri", i):
                out.append("%d" % self.bri)
                i += 4
            elif text.startswith("@seg", i):
                out.append(seg)
                i += 4
            elif text.startswith("@each(", i):
                depth, e = 1, i + 6
                while e < len(text):
                    depth += {"(": 1, ")": -1}.get(text[e], 0)
                    if not depth:
                        break
                    e += 1
                else:
                    return None
                part = text[i + 6:e]
                out.append("[%s]" % ",".join('{"id":%d,%s}' % (s["id"], part) for s in self.segs if "id" in s))
                i = e + 1
            else:
                return None
        return "".join(out)

    def keep(self, state):
        """What of a WLED light's own state puts it back; False when this is not one."""
        try:
            on, bri, segs = state["on"], state["bri"], state["seg"]
            if not isinstance(on, bool) or not 0 <= bri <= 255 or not isinstance(segs, list):
                return False
            segs = [dict((k, s[k]) for k in KEEP if k in s) for s in segs if isinstance(s, dict) and "id" in s]
            if not segs:
                return False
            self.on, self.bri, self.segs = on, int(bri), segs
            playlist = state.get("pl", -1)              # one that was running: its preset starts it again
            self.preset = playlist if isinstance(playlist, int) and playlist > 0 else 0
            self.saved = True
            return True
        except (KeyError, TypeError, ValueError):
            return False


class Lights(object):
    def __init__(self, log, lights, sounds, room=False):
        self.log, self.lights, self.sounds, self.room = log, lights, sounds, room
        self.playing = self.mb = False
        self.shot, self.shot_seq, self.shot_at, self.base_at = None, 0, 0.0, 0.0
        self.jp_at, self.mb_since = -1e9, None
        self.cv = threading.Condition()
        for l in lights:
            th = threading.Thread(target=self._run, args=(l,), name="pad-room-light-%d" % l.no)
            th.daemon = True
            th.start()

    def _room(self, what):
        if self.room:                   # PAD-2616: the app's drawn room follows the log
            self.log("room: " + what)

    # ------------------------------------------------------------------ the game's thread
    def game(self):
        """A game starts (or one going on is started over)."""
        with self.cv:
            self.playing, self.mb, self.shot, self.base_at, self.mb_since = True, False, None, _clock(), None
            self._room("playing")
            for l in self.lights:
                if l.touched:           # still as the last game left it: what was kept holds
                    continue
                l.need_save, l.saved, l.save_bad, l.preset_due = True, False, 0, False
                l.on, l.bri, l.segs = True, 128, [{"id": 0}]
            self.cv.notify_all()

    def over(self):
        with self.cv:
            if not self.playing:
                return
            self.playing, self.mb, self.shot, self.base_at = False, False, None, _clock()
            self._room("over")
            for l in self.lights:
                l.over_at = self.base_at
                if not l.touched:
                    l.need_save = False
                self.log("room lights: light %d - game over: %d look(s) taken so far, %d not taken, the slowest answer "
                         "%d ms" % (l.no, l.taken, l.lost, l.slowest * 1000))
                l.slowest = 0.0
            self.cv.notify_all()

    def balls(self, n):
        """The balls in play, each tick (below 0: not known)."""
        if not self.playing or n < 0:
            return
        many, now = n >= 2, _clock()
        if many == self.mb:
            self.mb_since = None
        elif self.mb_since is None:
            self.mb_since = now
        elif now - self.mb_since >= (MB_ON if many else MB_OFF):
            with self.cv:
                self.mb, self.mb_since, self.base_at = many, None, now
                self._room("multiball on" if many else "multiball off")
                self.cv.notify_all()

    def tilt(self):
        self._shot("tilt")

    def sound(self, name):
        """The game plays *name*: a jackpot's sound flashes the lights."""
        if not self.playing or not self.sounds:
            return
        try:
            if name not in self.sounds:
                return
        except TypeError:               # a key that is no name
            return
        now = _clock()
        late, self.jp_at = now - self.jp_at < JACKPOT_GAP, now
        if not late:
            self._shot("jackpot")

    def _shot(self, look):
        with self.cv:
            if not self.playing:
                return
            self.shot, self.shot_at = look, _clock()
            self.shot_seq += 1
            self._room(look)
            self.cv.notify_all()

    # ------------------------------------------------------------------ a light's thread
    def _wanted(self, l, now):
        if self.playing and self.shot in l.looks:
            on = l.shows == self.shot and l.shot_until > now
            if l.shot_seq != self.shot_seq:
                if on:
                    l.shot_seq = self.shot_seq          # one flash
                elif l.shows != self.shot and now - self.shot_at < LATE:
                    return self.shot
            if l.shot_seq == self.shot_seq and on:
                return self.shot
        if self.playing and self.mb and "multiball" in l.looks:
            return "multiball"
        if self.playing and "playing" in l.looks:
            return "playing"
        return "over"

    def _pick(self, l, now):
        """(what to send, which half of a pulse), or None: nothing."""
        want = self._wanted(l, now)
        if not self.playing and not l.touched and not l.preset_due:
            return None
        if l.need_save and not l.touched:
            if l.wled or "save" in l.looks:
                return "save", 0
            l.need_save = False
        if want == "over" and not l.touched:            # as it was before the game already
            return ("preset", 0) if l.preset_due else None
        if not self.playing and now - l.over_at > GIVE_UP:
            self.log("room lights: a light has not answered for ten minutes after the game; it is left as it is")
            l.touched, l.shows = False, "over"
            return None
        if l.shows == want:
            secs, bodies = l.looks.get(want, (0, ()))
            if len(bodies) < 2 or want not in ("playing", "multiball") or now - l.phase_at < secs:
                return None
            return want, 1 - l.phase
        return want, 0

    def _sleep(self, l, now):
        """Until when nothing changes by itself (a flash's end, a pulse's other half), at most."""
        at = [now + 5.0]
        if l.shows in FLASH:
            at.append(l.shot_until)
        elif self.playing and len(l.looks.get(l.shows, (0, ()))[1]) > 1:
            at.append(l.phase_at + l.looks[l.shows][0])
        return max(0.005, min(at) - now)

    def _run(self, l):
        while True:
            try:
                self._turn(l)
            except Exception:                           # noqa: BLE001 - never the game's trouble
                self.log("room lights: light %d - %s" % (l.no, traceback.format_exc()))
                time.sleep(5.0)

    def _turn(self, l):
        with self.cv:
            now = _clock()
            got = self._pick(l, now)
            if got is None:
                self.cv.wait(self._sleep(l, now))
                return
            doing, phase = got
            seq = self.shot_seq
            get, text = doing == "save" and l.wled, ""
            if doing == "preset":
                text = '{"ps":%d}' % l.preset
            elif not get:
                bodies = l.looks.get(doing, (0, ("",)))[1]
                if doing == "over" and l.wled and not l.saved and "normal" in l.looks:
                    bodies = l.looks["normal"][1]
                text = l.body(bodies[phase]) or ""
        why, status, state = "a look did not fit", 0, None
        if get or text:
            why, status, state = self._ask(l, "GET" if get else "POST", text, doing not in ("save", "preset"))
        with self.cv:
            end = _clock()
            if not why and get and not l.keep(state):
                why, l.save_bad = "what it shows could not be read", l.save_bad + 1
            elif why and get and status:
                l.save_bad += 1
            if why:
                self._failed(l, doing, why, status)
            else:
                self._took(l, doing, phase, seq, now, end)
                return
        pause = 0.1 * (1 << l.fails) if l.fails < 5 else 5.0 if self.playing else 15.0
        until = end + pause
        while _clock() < until:                         # a game's start or end does not hurry it
            time.sleep(min(0.25, max(0.0, until - _clock())) + 0.001)

    def _failed(self, l, doing, why, status):
        l.lost += 1
        if not l.down:
            self.log("room lights: light %d - %s%s; it is tried again until it takes one" % (
                l.no, why, " (HTTP %d)" % status if status else ""))
        l.down, l.fails = True, min(1000, l.fails + 1)
        if doing == "save" and l.save_bad >= 3 and l.need_save:
            l.need_save = False
            self.log("room lights: light %d - what it showed could not be read: it gets its normal look at the "
                     "game's end" % l.no)
        if doing == "preset" and l.fails >= 3:
            l.preset_due = False

    def _took(self, l, doing, phase, seq, began, now):
        if l.down:
            self.log("room lights: light %d - it answers again" % l.no)
        l.down, l.fails, l.slowest = False, 0, max(l.slowest, now - began)
        if doing == "save":
            l.need_save = False
            if l.wled:
                self.log("room lights: light %d - before the game: %s, brightness %d, %d segment(s)%s" % (
                    l.no, "on" if l.on else "off", l.bri, len(l.segs), ", a playlist running" if l.preset else ""))
            return
        if doing == "preset":
            l.preset_due = False
            return
        l.taken += 1
        if l.was != doing:
            since = self.shot_at if doing in FLASH else l.shot_until if l.was in FLASH else self.base_at
            self.log("room lights: light %d shows its %s look, %d ms after" % (l.no, doing, (now - since) * 1000))
        l.shows, l.phase, l.phase_at = doing, phase, now
        if doing in FLASH:
            l.shot_seq, l.shot_until = seq, now + l.looks[doing][0]
        if doing == "over":
            l.touched = False
            l.preset_due = l.wled and l.saved and l.preset > 0

    def _ask(self, l, method, text, look):
        """(what went wrong or "", the HTTP status, a GET's JSON): one HTTP/1.0 request."""
        s = None
        try:
            try:
                s = socket.create_connection((l.host, l.port), WAIT)
            except socket.timeout:
                return "it did not answer", 0, None
            except (socket.error, OSError) as e:
                no = getattr(e, "errno", 0)
                return ("it refused the connection" if no == 111 else "no way to its address" if no in (101, 113) else
                        "the connection failed"), 0, None
            if look:                    # from here on it may have changed, answer or not
                with self.cv:
                    l.touched = True
                    l.was, l.shows = l.shows or l.was, None
            data = text.encode("utf-8")
            end = _clock() + WAIT
            s.settimeout(WAIT)
            s.sendall(("%s %s HTTP/1.0\r\nHost: %s:%d\r\nUser-Agent: PAD-room-lights\r\nContent-Type: application/json"
                       "\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (
                           method, l.path, l.host, l.port, len(data))).encode("ascii") + data)
            got = b""
            try:
                while len(got) < ANSWER_MAX and (method == "GET" or len(got) < 12):
                    s.settimeout(max(0.01, end - _clock()))
                    c = s.recv(4096)
                    if not c:
                        break
                    got += c
                    m = re.search(br"(?i)\r\ncontent-length: *(\d+)[^\n]*\r\n", got)
                    if m and b"\r\n\r\n" in got and len(got.split(b"\r\n\r\n", 1)[1]) >= int(m.group(1)):
                        break
            except (socket.timeout, socket.error, OSError):
                if method == "GET" or len(got) < 12:
                    return "it sent no answer", 0, None
            m = re.match(br"HTTP/\d\.\d (\d{3})", got)
            if not m:
                return ("its answer is not HTTP" if got else "it sent no answer"), 0, None
            status = int(m.group(1))
            if not 200 <= status <= 299:
                return "it refused what was sent", status, None
            state = None
            if method == "GET":
                try:
                    state = json.loads(got.split(b"\r\n\r\n", 1)[1].decode("utf-8", "replace"))
                except (IndexError, ValueError):
                    pass
                if isinstance(state, dict) and isinstance(state.get("state"), dict):
                    state = state["state"]
            return "", status, state
        except (socket.timeout, socket.error, OSError):
            return "it hung up", 0, None
        finally:
            if s is not None:
                try:
                    s.close()
                except Exception:                       # noqa: BLE001
                    pass


def read(text, log):
    """([Light], the jackpot sounds, whether the moments are said in the log) of scorefeed.cfg's lines."""
    lights, sounds, room = {}, set(), False
    for raw in text.splitlines():
        ln, w = raw.strip(), raw.strip().split(None, 4)
        if ln == "room":
            room = True
            continue
        if ln.startswith("jackpot sound "):
            if len(sounds) < SOUNDS:
                sounds.add(ln[14:].strip())
            continue
        if not w or w[0] not in ("light", "look"):
            continue
        bad = ""
        no = int(w[1]) if len(w) > 1 and w[1].isdigit() else 0
        if not 1 <= no <= LIGHTS:
            bad = "its number is not 1 to 4"
        elif w[0] == "light":
            m = _URL.match(w[3]) if len(w) > 3 else None
            if len(w) < 3 or w[2] not in ("wled", "post"):
                bad = "not a kind of light"
            elif not m or max(int(x) for x in m.group(1).split(".")) > 255 or not 0 < int(m.group(2) or 80) < 65536:
                bad = "its address is not an http:// one with an IPv4 address"
            else:
                lights[no] = Light(no, w[2] == "wled", str(m.group(1)), int(m.group(2) or 80), str(m.group(3) or "/"))
        elif no not in lights:
            bad = "a look of a light that is not there"
        elif len(w) < 5 or w[2] not in MOMENTS or not w[3].isdigit() or not w[4].startswith("{"):
            bad = "not a look"
        else:
            secs, bodies = lights[no].looks.get(w[2], (0, []))
            secs = int(w[3]) / 1000.0
            bodies = (bodies + [w[4]])[:2]
            if w[2] in FLASH or (w[2] in MOMENTS[:3] and len(bodies) == 2):
                secs = max(secs, FLASH_MIN)
            lights[no].looks[w[2]] = (secs, bodies)
        if bad:
            log("room lights: %s - %s" % (ln[:60], bad))
    return [lights[n] for n in sorted(lights)], sounds, room


def make(folder, log):
    """The Lights scorefeed.cfg in *folder* asks for (with a score feed or without), or None."""
    path = os.path.join(folder, "scorefeed.cfg")
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        lights, sounds, room = read(f.read(), log)
    if not lights and not room:
        return None
    log("room lights: armed - %d light(s), %d jackpot sound(s)" % (len(lights), len(sounds)))
    if room:
        log("room: ready")
    return Lights(log, lights, sounds, room)
