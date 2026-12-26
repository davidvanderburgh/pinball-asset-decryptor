"""padmix_proc.py - the game's sounds, the music's dip and the balls while a custom mode runs, on the games written in
Python (PAD-2367): game_sounds, music_duck, auto_launch and hold_ball of MODES.md, beside padmodes_proc.py.

Python 2.7 and 3 alike: the games run 2.7.

  the sounds   a refused sound is played at volume 0, not skipped: a game that waits for a callout's end still gets it.
               What was playing when the mode began fades over FADE s.
  the dip      each game's own: the share of the music it keeps is swapped for the mode's while the mode runs.
  the balls    a ball LANE_S in the shooter lane is launched; every eject is kept while the ball is held, and sent
               when it is let go.
"""
import sys
import traceback

try:
    from . import padvideo_proc as PV
except (ImportError, ValueError):
    PV = None               # padmodes_proc.py hands its own copy over (Mix(..., gate=))

FADE = 0.3
LANE_S, LANE_AGAIN, LANE_SLOW, LANE_TRIES = 0.5, 2.5, 10.0, 4
HOLD_MAX = 60.0
KINDS = ("fx", "speech", "fanfare")
LIGHT = 0.708
#: never held back: what the player's flippers and the playfield's own kickers need, and what only lights or shakes
FREE_WORDS = ("flipper", "sling", "pop", "bumper", "shaker", "knocker", "bell", "motor", "topper", "light", "flash",
              "lamp", "led", "gi", "spot")
LANES = ("shooter_lane", "shooterLane", "shooter", "shooterlane")
LAUNCHES = ("autolaunch", "autoplunge", "autoplunger", "launch", "plunger", "plunge")


def heard(v):
    """game_sounds -> None (all of them) or the set of kinds heard."""
    w = (v or "").replace(",", " ").lower().split()
    if not w or w == ["all"]:
        return None
    return set() if w == ["none"] else set(x for x in w if x in KINDS)


def share(v):
    """music_duck -> None (the game's own dip) or the share of the music kept, 0-1."""
    w = (v or "").strip().lower()
    if w in ("", "game"):
        return None
    if w == "light":
        return LIGHT
    if w == "none":
        return 1.0
    try:
        return max(0, min(100, int(w))) / 100.0
    except ValueError:
        return None


def parse(m, cfg):
    yes = lambda k, d: (cfg.get(k) or d).strip().lower() in ("yes", "on", "1", "true")
    m["launch"] = bool(cfg.get("multiball")) and yes("auto_launch", "yes")
    m["no_launch"] = not yes("auto_launch", "yes")
    m["hold"] = yes("hold_ball", "no")
    m["heard"], m["duck"] = heard(cfg.get("game_sounds")), share(cfg.get("music_duck"))
    m["hud"] = yes("hud", "no")
    m.update(mx_heard=None, mx_duck=None, mx_at=0)


def hud_free(at):
    """title.cfg's hud_at (x y w h of the score's strip, % of the screen) -> the biggest part of the screen beside it."""
    try:
        x, y, w, h = [float(v) for v in str(at or "").split()]
    except ValueError:
        return None
    parts = [(0, 0, 100, y), (0, y + h, 100, 100 - y - h), (0, 0, x, 100), (x + w, 0, 100 - x - w, 100)]
    best = max(parts, key=lambda p: p[2] * p[3] if p[2] > 0 and p[3] > 0 else 0)
    return best if best[2] > 0 and best[3] > 0 else None


def hud_box(box, free):
    """The part of a picture's box that lies in the free part of the screen, or the free part when none does."""
    x, y = max(box[0], free[0]), max(box[1], free[1])
    x2, y2 = min(box[0] + box[2], free[0] + free[2]), min(box[1] + box[3], free[1] + free[3])
    b = (x, y, x2 - x, y2 - y) if x2 > x and y2 > y else free
    return tuple(int(v) for v in b)


# ------------------------------------------------------------------------------------------------ the sound channels
class _Pygame(object):
    """pygame's mixer: Spooky's P-ROC games and The Big Lebowski."""
    splits = False              # its effects and its fanfares are one kind

    def __init__(self, mixer, voice=None):
        self.mixer, self.voice = mixer, voice

    def busy(self):
        out = []
        for i in range(self.mixer.get_num_channels()):
            c = self.mixer.Channel(i)
            if c.get_busy():
                out.append((i, c.get_sound()))
        return out

    def volume(self, i):
        return self.mixer.Channel(i).get_volume()

    def set_volume(self, i, v):
        self.mixer.Channel(i).set_volume(v)


class _Sdl(object):
    """SDL2_mixer: American Pinball's procgame, a channel for each kind of sound."""
    splits = True

    def __init__(self, mod, sc):
        self.mod, self.sc = mod, sc
        self.voice = getattr(mod, "TYPE_VOICE", 1)

    def busy(self):
        out = []
        for i, c in enumerate(self.sc.channels):
            if i and self.mod.Mix_Playing(i):       # channel 0 is the music's
                out.append((i, getattr(c, "key", None)))
        return out

    def volume(self, i):
        return self.mod.Mix_Volume(i, -1) / 128.0

    def set_volume(self, i, v):
        self.mod.Mix_Volume(i, int(round(v * 128)))


class Mix(object):
    """One runtime's: `rt` its PadRuntime, `log` its log, `clock` the time it runs on, `gate` padvideo_proc.Gate."""

    def __init__(self, rt, log, clock, gate=None):
        self.rt, self.log, self.clock = rt, log, clock
        self.Gate = gate or (PV and PV.Gate)
        self.seq = 0
        self.sc = self.back = None      # the game's sound controller, and its channels as one of the classes above
        self.dip = None                 # how this game dips its music: "effect", "duck", "dp" or None
        self.owner = {}                 # id(sound) -> (sound, key, kind)
        self.down = {}                  # channel -> [sound, its own volume, the volume we left it at, since, fading]
        self.kinds = None               # the kinds heard at the last tick
        self.mine = {}                  # key -> until: sounds of the mode's own
        self.talk = None                # (channel, sound): our own voice on a channel of its own
        self.now_key = None
        self.lane = [0.0, 0, 0.0]       # in the lane since, launches tried, the next one
        self.lane_sw = self.lane_coil = 0
        self.gate = None
        self.hold_m, self.hold_at = None, 0.0
        self.broken = False

    # -------------------------------------------------------------- which mode decides
    def started(self, m):
        self.seq += 1
        m["mx_at"], m["mx_heard"], m["mx_duck"] = self.seq, m.get("heard"), m.get("duck")
        if m.get("heard") is not None:
            self.log("%s: the game's sounds heard: %s (game_sounds)" % (m["name"], " ".join(sorted(m["heard"])) or "none"))
        if m.get("duck") is not None:
            self.log("%s: %d%% of the music is kept under a callout (music_duck)" % (m["name"], round(m["duck"] * 100)))
        self.sound_tick(self.clock())
        if m.get("hold"):
            self.hold(m, True)

    def stopped(self, m):
        if self.hold_m is m:
            self.release("the mode ended")
        self.sound_tick(self.clock())

    def asked(self, key):
        """The value of the running mode started last that has one, else None."""
        ms = [m for m in self.rt.pad_modes if m["running"] and not m.get("carried") and m.get(key) is not None]
        return max(ms, key=lambda m: m["mx_at"])[key] if ms else None

    def refused(self, kind):
        h = self.asked("mx_heard")
        return h is not None and kind not in h

    # -------------------------------------------------------------- the game's sounds
    def _join(self):
        """The game's sound controller now (a game may make a new one) and how it plays and dips."""
        snd = getattr(self.rt.game, "sound", None)
        sc = snd._sc() if hasattr(snd, "_sc") else snd
        if sc is self.sc:
            return self.back
        self.sc, self.back, self.dip, self.owner, self.down = sc, None, None, {}, {}
        if getattr(snd, "pad_apiav", False) or type(sc).__module__ == "ApiLib.avController":
            return None             # PAD-2375: apiav plays the sounds, and padapiav.py holds the game's back
        mod = sys.modules.get(type(sc).__module__)
        if hasattr(mod, "Mix_Volume") and hasattr(sc, "channels"):
            self.back = _Sdl(mod, sc)
        else:
            mixer = getattr(mod, "mixer", None) or getattr(getattr(mod, "pygame", None), "mixer", None)
            if mixer is not None:
                self.back = _Pygame(mixer, getattr(mod, "CH_VOICE", None))
        if hasattr(snd, "_sc"):
            self.dip = "dp"
        elif hasattr(sc, "_SoundController__music_ducking"):
            self.dip = "effect"
            self._wrap_effect(sc)
        elif self.back is not None and self.back.splits and hasattr(sc, "duck"):
            self.dip = "duck"
            self._wrap_duck(sc)
        return self.back

    def kind_of(self, key, entry):
        if hasattr(self.rt.game.sound, "_sc"):      # The Big Lebowski: by the sound's name, as its own play() does
            return "speech" if key[:6] == "voice_" or key[:7] == "dialog_" or (
                key.startswith("pad_sound_") and key in self.mine) else "fx"
        if isinstance(entry, dict):
            return "speech" if entry.get("is_voice") else "fx"
        mod = sys.modules.get(type(self.sc).__module__)
        t = [getattr(x, "sound_type", None) for x in entry or ()]
        return ("speech" if getattr(mod, "TYPE_VOICE", 1) in t else
                "fanfare" if getattr(mod, "TYPE_FANFARE", 3) in t else "fx")

    def _find(self, snd):
        """(key, kind) of what a channel plays: a pygame Sound, or (American Pinball) the key itself."""
        sounds = getattr(self.sc, "sounds", None) or {}
        if self.back.splits:
            return snd, self.kind_of(snd, sounds.get(snd))
        got = self.owner.get(id(snd))
        if got is None or got[0] is not snd:
            got = (snd, None, None)
            for key, entry in list(sounds.items()):
                lst = entry.get("sound_list") if isinstance(entry, dict) else entry
                if any(x is snd for x in lst or ()):
                    got = (snd, key, self.kind_of(key, entry))
                    break
            self.owner[id(snd)] = got
        return got[1], got[2]

    def mark(self, key):
        """This sound is the mode's own for as long as it lasts: heard whatever game_sounds says."""
        entry = (getattr(self.sc, "sounds", None) or {}).get(key)
        lst = entry.get("sound_list") if isinstance(entry, dict) else entry
        secs = 0.0
        for x in lst or ():
            try:
                secs = max(secs, float(x.get_length()))
            except Exception:
                secs = max(secs, float(getattr(x, "duration", 0) or 0))
        self.mine[key] = self.clock() + (secs or 10.0) + 0.5

    def own_voice(self, key):
        """Our callout while the game's are silenced: on a channel of its own, not behind one nobody hears."""
        if self._join() is None or not self.refused("speech"):
            return False
        entry = (getattr(self.sc, "sounds", None) or {}).get(key)
        if self.back.splits:                        # one channel for voices: the silent one makes room
            if self.back.mod.Mix_Playing(self.back.voice):
                self.back.mod.Mix_HaltChannel(self.back.voice)
            return False
        lst = entry.get("sound_list") if isinstance(entry, dict) else entry
        c = self.back.mixer.find_channel() if lst else None
        if c is None:
            return False
        c.play(lst[0])
        c.set_volume(getattr(self.sc, "volume", 1.0) if self.dip != "dp" else self.sc.get_voice_volume())
        self.talk = (c, lst[0])
        self._own_dip(True)
        return True

    def talking(self):
        if self.talk is not None and not (self.talk[0].get_busy() and self.talk[0].get_sound() is self.talk[1]):
            self.talk = None
            self._own_dip(False)
        return self.talk is not None

    def sound_tick(self, now):
        if self.broken:
            return
        try:
            self._sound_tick(now)
        except Exception:
            self.broken = True
            self.log("game_sounds and music_duck stopped: %s" % traceback.format_exc())

    def _sound_tick(self, now):
        want = self.asked("mx_heard")
        if self._join() is None:
            return
        self.talking()
        if self.dip == "dp":
            self._dp_dip()
        if want is None and not self.down:
            self.kinds = None
            return
        began = want != self.kinds
        self.kinds = None if want is None else set(want)
        for k in [k for k, t in self.mine.items() if now > t]:
            del self.mine[k]
        playing = dict(self.back.busy())
        for ch in list(self.down):
            snd = playing.get(ch)
            d = self.down[ch]
            if snd is None or snd is not d[0] or not self._quiet(want, snd):
                if snd is None or snd is d[0]:      # a new sound on a pygame channel has its own volume already
                    self.back.set_volume(ch, d[1])
                elif self.back.splits:
                    self.back.set_volume(ch, d[1])
                del self.down[ch]
        for ch, snd in playing.items():
            if not self._quiet(want, snd):
                continue
            d = self.down.get(ch)
            cur = self.back.volume(ch)
            if d is None or cur > d[2] + 0.02:      # new here, or played again
                d = self.down[ch] = [snd, cur, cur, now, began and d is None]
            k = max(0.0, 1.0 - (now - d[3]) / FADE) if d[4] else 0.0
            if d[2] > 0 or cur > 0:
                d[2] = d[1] * k
                self.back.set_volume(ch, d[2])

    def _quiet(self, want, snd):
        if want is None or (self.talk is not None and snd is self.talk[1]):
            return False
        key, kind = self._find(snd)
        return kind is not None and key not in self.mine and kind not in want

    # -------------------------------------------------------------- the music's dip
    def _keep(self, ours):
        """The share of the music this callout keeps: None = the game's own; a silenced one dips nothing."""
        if self.refused("speech") and not ours:
            return 1.0
        return self.asked("mx_duck")

    def _wrap_effect(self, sc):
        """Spooky's: __music_ducking(on) sets music_ducking_effect, the share kept, and applies it."""
        orig = getattr(sc, "_SoundController__music_ducking")

        def ducking(enable):
            if not enable and self.talk is not None:
                return None                         # our own callout is still on
            r = orig(enable)
            keep = self._keep(self.talk is not None or self.now_key in self.mine) if enable else None
            if keep is not None and getattr(sc, "ducking_enabled", True):
                sc.music_ducking_effect = keep
                sc._SoundController__set_volume(sc.volume)
            return r
        setattr(sc, "_SoundController__music_ducking", ducking)

    def _wrap_duck(self, sc):
        """American Pinball's: _play(key) calls duck(share, speed, channel) for a sound that dips the music."""
        play, duck = sc._play, sc.duck

        def _play(key, *a, **k):
            was, self.now_key = self.now_key, key
            try:
                return play(key, *a, **k)
            finally:
                self.now_key = was

        def ducked(value, *a, **k):
            key = self.now_key
            if key is not None and value < 1:
                kind = self.kind_of(key, sc.sounds.get(key))
                if key not in self.mine and self.refused(kind):
                    value = 1.0
                else:
                    keep = self.asked("mx_duck")
                    value = value if keep is None else keep
            return duck(value, *a, **k)
        sc._play, sc.duck = _play, ducked

    def _own_dip(self, on):
        if self.dip == "effect":
            try:
                self.sc._SoundController__music_ducking(on)
            except Exception:
                self.log("our callout could not dip the music: %s" % traceback.format_exc())

    def _dp_dip(self):
        """The Big Lebowski's: its MusicController keeps VOICE_MUSIC_VOLUME of the music under a voice line and
        SEQUENCE_MUSIC_VOLUME under a scene; it tweens _voice_tween_volume there and back."""
        mc = sys.modules["dp"].MusicController.instance
        if mc is None:
            return
        keep = self._keep(False)
        names = ("VOICE_MUSIC_VOLUME", "SEQUENCE_MUSIC_VOLUME")
        for n in names:
            own = n in mc.__dict__
            if keep is None and own:
                delattr(mc, n)
            elif keep is not None and (not own or mc.__dict__[n] != keep):
                setattr(mc, n, keep)
        if self.talk is not None:                   # its own controller does not know our callout
            deep = self.asked("mx_duck")
            deep = type(mc).VOICE_MUSIC_VOLUME if deep is None else deep
            mc._voice_tween_volume = max(deep, mc._voice_tween_volume - 0.1)
            self.dp_ours = True
        elif getattr(self, "dp_ours", False):
            mc._voice_tween_volume = min(1.0, mc._voice_tween_volume + 0.05)
            self.dp_ours = mc._voice_tween_volume < 1.0

    # -------------------------------------------------------------- the balls
    def _lane(self):
        if self.lane_sw == 0:
            self.lane_sw = None
            t = getattr(self.rt.game, "trough", None)
            for n in (getattr(t, "shooter_lane_switchname", None),) + LANES:
                self.lane_sw = self.lane_sw or (n and self._named("switches", (n,)))
            if self.lane_sw is None:
                self.log("auto_launch: this game has no shooter lane switch by name")
        return self.lane_sw

    def _named(self, group, names):
        try:
            items = list(getattr(self.rt.game, group, None) or ())
        except TypeError:
            return None
        for n in names:
            for it in items:
                if (getattr(it, "name", "") or "").lower() == n.lower():
                    return it
        return None

    def launch_coil(self):
        if self.lane_coil == 0:
            t = getattr(self.rt.game, "trough", None)
            n = getattr(t, "plunge_coilname", None)
            self.lane_coil = self._named("coils", (n,)) if n else None
            if self.lane_coil is None and hasattr(getattr(t, "autolaunch_coil", None), "pulse"):
                self.lane_coil = t.autolaunch_coil          # PAD-2375: ApiLib's TroughController ("autoFire")
            if self.lane_coil is None:
                try:
                    items = list(getattr(self.rt.game, "coils", None) or ())
                except TypeError:
                    items = []
                for w in LAUNCHES:
                    for it in items:
                        s = (getattr(it, "name", "") or "").lower().replace("_", "")
                        if self.lane_coil is None and w in s and not any(f in s for f in ("light", "lamp", "led", "flash")):
                            self.lane_coil = it
        return self.lane_coil

    def ball_tick(self, now, live):
        if self.hold_m is not None:
            tilted = bool(getattr(self.rt.game, "game_tilted", False))
            if not live or tilted or now - self.hold_at >= HOLD_MAX:
                self.release("the ball is over" if not live else "the game tilted" if tilted else
                             "%d seconds are up" % HOLD_MAX)
            return
        m = next((m for m in self.rt.pad_modes if m["running"] and m.get("launch") and m.get("mb_served")), None)
        if m is None and hasattr(self.rt, "pr_drain"):
            m = self.rt.pr_drain()                  # a challenge game that is over: a ball in the lane goes too
        if m is None or not live:
            self.lane = [0.0, 0, 0.0]
            return
        sw = self._lane()
        if sw is None:
            return
        if not sw.is_active():
            self.lane = [0.0, 0, 0.0]
            return
        since, tries, at = self.lane
        if not since:
            self.lane = [now, 0, now + LANE_S]
        elif now >= at:
            c = self.launch_coil()
            if c is None:
                if not tries:
                    self.log("%s: auto_launch: this game has no launch coil by name" % m["name"])
                self.lane = [since, 1, now + 3600]
                return
            c.pulse()
            tries += 1
            self.lane = [since, tries, now + (LANE_AGAIN if tries < LANE_TRIES else LANE_SLOW)]
            self.log("%s: a ball in the shooter lane is launched (%s, try %d)" % (m["name"], c.name, tries))

    def hold(self, m, on):
        if not on:
            if self.hold_m is not None:
                self.release("its blocks let it go")
            return
        if self.hold_m is not None or self.Gate is None:
            return
        gate = self.gate = _HoldGate(self.rt.game, self.log)
        gate.open()
        if not gate.patched:
            self.log("%s: hold_ball cannot work: this game's coils cannot be reached" % m["name"])
            gate.close()
            self.gate = None
            return
        self.hold_m, self.hold_at = m, self.clock()
        self.log("%s: the ball is held: every eject waits (hold_ball)" % m["name"])

    def release(self, why):
        if self.hold_m is None:
            return
        m, gate = self.hold_m, self.gate
        self.hold_m = self.gate = None
        kept = [gate.last[n] for n in gate.order if n in gate.last]
        gate.close()
        c = self.launch_coil()
        sent = []
        for orig, drv, a, kw, _name in kept:
            if drv is c:
                continue                # the launch button was dead: no launch now
            try:
                orig(drv, *a, **kw)
                sent.append(getattr(drv, "name", "?"))
            except Exception:
                self.log("%s: %s could not be sent: %s" % (m["name"], getattr(drv, "name", "?"), traceback.format_exc()))
        self.log("%s: the ball is let go (%s): %s" % (m["name"], why, " ".join(sent) or "no eject was waiting"))

    def ours(self, on):
        """Around a coil the mode itself fires: the gate lets it through."""
        if self.gate is not None:
            self.gate.pass_all = on

    # -------------------------------------------------------------- the blocks
    def hear(self, m, every):
        m["mx_heard"] = None if every else set()
        if every and any(x is not m and x["running"] and x.get("mx_heard") is not None for x in self.rt.pad_modes):
            m["mx_heard"] = set(KINDS)              # this mode decides, over one started before it
        self.log("%s: the game's sounds %s (blocks)" % (m["name"], "are back" if every else "are off"))
        self.sound_tick(self.clock())

    def duck(self, m, keep):
        m["mx_duck"] = max(0, min(100, keep)) / 100.0
        self.log("%s: %d%% of the music is kept under a callout (blocks)" % (m["name"], round(m["mx_duck"] * 100)))


def _hold_gate():
    base = PV.Gate if PV else object

    class HoldGate(base):
        """padvideo_proc's gate for hold_ball: flippers, slings and pops still work, a coil the game turns off is
        off, and the calls are kept in the order they came."""
        NAMES = ("pulse", "future_pulse", "patter", "pulsed_patter", "schedule", "enable", "disable")

        def __init__(self, game, log):
            base.__init__(self, game, log)
            self.order, self.pass_all = [], False

        def passes(self, n):
            return self.pass_all or any(w in n.lower() for w in FREE_WORDS)

        def kept(self, n):
            if n in self.order:
                self.order.remove(n)
            self.order.append(n)
    return HoldGate


def use(pv):
    """padmodes_proc.py's own padvideo_proc, however it was loaded."""
    global PV, _HoldGate
    PV = pv
    _HoldGate = _hold_gate()


_HoldGate = _hold_gate()
