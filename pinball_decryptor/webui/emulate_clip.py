"""Save a video, on the Replay a machine game cards (PAD-2469): a stretch of the picked game as one .mp4.

The card's own replay runs once more, hidden, and keeps the picture, the sound and the lights of the stretch
(tools/spike2_emu/clipcap.py); :mod:`..core.game_clip` then draws them into the video. Shared by the Stern, Jersey Jack
and Spooky cards; each says how its replay is started (``_clip_begin``) and stopped (``_clip_halt``).

State: ``mreplay.clip`` of the card's namespace, one dict. What the card's picture and the line under it show (PAD-2763):
``tl`` the game's balls and big scores (game_clip.film_line), ``part`` the chosen stretch, ``at_ms`` and ``speed`` where
the replay or the drawing is in the game and how fast it goes, ``take`` a number that changes when it starts over,
``rec`` whether it is inside the stretch, ``pic`` the newest picture, ``stopping``, ``ver`` the finished file's age.
Times are ms into the game.
"""
import collections
import os
import re
import shutil
import threading
import time

from ..core import game_clip as GC, machine_replay as MRP, play_stats
from .tabs.base import rpc


def seconds_of(text):
    """The seconds "m:ss", "h:mm:ss" or a plain number of seconds says, or None."""
    m = re.fullmatch(r"\s*(?:(?:(\d+):)?(\d+):)?(\d+(?:\.\d+)?)\s*", str(text if text is not None else ""))
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3)) if m else None


def clock(s):
    return "%d:%02d" % divmod(int(round(s)), 60)


def cut_label(cut, players):
    """What the list calls *cut*."""
    ball = "ball %d" % cut.ball + (", player %d" % cut.player if players > 1 else "") if cut.ball else ""
    name = {"best": "Best ball (%s)" % ball, "game": "Whole game", "ball": ball.capitalize() or "Last ball"}[cut.kind]
    points = ", %s points" % format(cut.points, ",") if cut.points else ""
    return "%s: %s%s" % (name, clock(cut.seconds), points)


def file_name(title, cut):
    """The name offered for the video."""
    what = {"best": "best ball", "game": "game", "part": "clip"}.get(cut.kind, "ball %d" % cut.ball)
    return (" ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", "%s %s" % (title, what)).split()) or "game") + ".mp4"


class ClipMixin:
    """The card's video RPCs. Needs the replay card's ``_mr``, ``_mr_push``, ``_mr_game``, ``_mr_running``,
    ``_post`` and ``window``."""

    #: for the time estimate: how fast the replay gets to the stretch, how long the rig takes to start, s, and to film
    #: and draw one second of the game: it is filmed at 4x (PAD-2709, PAD-2803), and 0.15 s goes to the drawing
    _CLIP_LEAD, _CLIP_BOOT, _CLIP_PACE = 4.0, 90, 0.4
    #: Spike 3 is filmed at 2x (tools/spike3_emu/s3replay.sh says why)
    _CLIP_PACE_S3 = 0.65

    #: nothing being made: what the picture and the line show of a run
    _CLIP_IDLE = dict(part=None, at_ms=None, speed=0.0, rec=False, pic="", stopping=False, again=False)

    def _clip_init(self):
        self._clip_lag = collections.deque(maxlen=40)
        self._clip_was = (0.0, 0.0)         # the last place shown, ms, and the rig's clock then
        self._clip_cut = self._clip_game = None
        self._clip_cancel = threading.Event()
        self._mr["clip"] = None

    def _clip_offer(self, g):
        """The stretches of *g* the list shows."""
        self._clip_cuts = {c.key: c for c in GC.cuts(g)}
        rows = [dict(key=c.key, label=cut_label(c, g.players), at=(c.start_ms - g.start_ms) // 1000,
                     secs=int(c.seconds)) for c in self._clip_cuts.values()]
        pace = self._CLIP_PACE_S3 if MRP.platform_of(g) == "spike3" else self._CLIP_PACE     # parity: dispatch, each rig films at its own speed
        self._mr["clip"] = dict(cuts=rows, length=int((g.end_ms - g.start_ms) // 1000), lead=self._CLIP_LEAD,
                                boot=self._CLIP_BOOT, pace=pace, state="", line="", frac=None, path="", warn="",
                                tl=GC.film_line(g), take=0, ver=0, **self._CLIP_IDLE)
        logs = self._mr_logs

        def scores():
            # a machine's flight record says every change of the score: seconds to read, so the card does not wait
            tl = GC.film_line(g, GC.recorded_board(logs.path, g))
            self._post(lambda: self._clip_set(tl=tl) if self._mr_logs is logs and self._mr_game() == g else None)
        threading.Thread(target=scores, daemon=True, name="pad-game-clip-scores").start()

    def _clip_set(self, **kw):
        if self._mr.get("clip") is not None:
            self._mr_push(clip=dict(self._mr["clip"], **kw))

    @staticmethod
    def _clip_name(g):
        return play_stats.title_name(g.title)

    def _clip_busy(self):
        return (self._mr.get("clip") or {}).get("state") in ("replay", "draw")

    @rpc
    def mreplay_clip(self, key, start="", end=""):
        """Save a video: ask where to, then replay the stretch *key* (``part``: from *start* to *end*, "m:ss")."""
        g = self._mr_game()
        if g is None or self._mr_running() or self._clip_busy():
            return False
        try:
            if key == "part":
                a, b = seconds_of(start), seconds_of(end)
                if a is None or b is None:
                    raise GC.ClipError("Type both times as minutes and seconds, like 1:30.")
                cut = GC.part(g, a, b)
            else:
                cut = self._clip_cuts.get(key)
                if cut is None:
                    return False
            if cut.seconds > GC.LONGEST:
                raise GC.ClipError("A video can be up to an hour long. Pick a shorter part.")
        except GC.ClipError as e:
            self._clip_set(state="failed", line=str(e), warn="", frac=None, **self._CLIP_IDLE)
            return False
        path = self.window.ask_save("game_clip", "Save the video", initialfile=file_name(self._clip_name(g), cut),
                                    filetypes=[("MP4 video", "*.mp4")], defaultextension=".mp4")
        if not path:
            return False
        self._clip_cut, self._clip_game, self._clip_path = cut, g, os.path.normpath(path)
        self._clip_cancel.clear()
        self._clip_lag.clear()
        self._clip_was = (0.0, 0.0)
        self._clip_set(**dict(self._CLIP_IDLE, state="replay", line="Starting the replay…", frac=None, warn="", path="",
                              part=[cut.start_ms - g.start_ms, cut.end_ms - g.start_ms],
                              take=self._mr["clip"]["take"] + 1))
        if not self._clip_begin(cut):
            self._clip_set(state="failed", line=self._mr["why"] or "The replay could not start.",
                           **self._CLIP_IDLE)
            self._clip_cut = None
            return False
        return True

    def _clip_arg(self):
        """The replay runners' ``--clip`` value for the video being made, or "" when this is a plain replay."""
        c = self._clip_cut
        return "%d:%d" % (c.start_ms, c.end_ms) if c else ""

    def _clip_at(self, at_ms, st):
        """The replay was *at_ms* into the game when its feeder wrote the state *st*."""
        cut, g = self._clip_cut, self._clip_game
        if cut is None or (self._mr["clip"] or {}).get("state") != "replay" or self._clip_cancel.is_set():
            return
        mono, speed = st.get("mono") or 0.0, 0.0 if st.get("paused") else float(st.get("speed") or 1.0)
        if mono and mono < self._clip_was[1]:
            return                                  # the state file of the run given up, still there (_clip_again)
        if mono:
            # the rig's clock is not this one's, but the quickest look in a while had next to no wait in it: what a look
            # took beyond that is how old it is. A feeder that is done writes no more, and the game goes on.
            old = time.monotonic() - mono
            self._clip_lag.append(old)
            age = old - min(self._clip_lag)
            at_ms += (age if st.get("done") else min(2.0, age)) * 1000 * speed
        a, b = cut.start_ms - g.start_ms, cut.end_ms - g.start_ms
        at_ms = int(max(0, min(b, at_ms)))
        self._clip_was = (at_ms, mono)
        kw = dict(at_ms=at_ms, speed=speed, rec=at_ms >= a, pic=self._clip_pic(self._mr_paths["out"]))
        if at_ms < a:
            self._clip_set(line="Playing up to %s, where the video starts…" % clock(a / 1000.0), frac=None, **kw)
        else:
            self._clip_set(line="Recording: %s of %s" % (clock((at_ms - a) / 1000.0), clock(cut.seconds)),
                           frac=min(1.0, (at_ms - a) / 1000.0 / max(1.0, cut.seconds)), **kw)

    @staticmethod
    def _clip_pic(folder):
        """The newest picture the recorder left in *folder* (clipcap.py EYES), or ""."""
        best = (0, "")
        for n in ("clip_live.png", "clip_live.jpg"):
            p = os.path.join(folder, n)
            try:
                best = max(best, (os.stat(p).st_mtime_ns, p))
            except OSError:
                pass
        return best[1]

    def _clip_again(self):
        """The rig fell behind and plays the whole game once more, at normal speed (PAD-2709)."""
        clip = self._mr.get("clip") or {}
        if self._clip_cut is None or clip.get("state") != "replay" or self._clip_cancel.is_set():
            return
        self._clip_lag.clear()
        self._clip_was = (0.0, self._clip_was[1] + 0.001)
        for n in ("clip_live.png", "clip_live.jpg"):            # the first try's
            try:
                os.unlink(os.path.join(self._mr_paths["out"], n))
            except OSError:
                pass
        self._clip_set(at_ms=None, speed=0.0, rec=False, pic="", again=True, frac=None, take=clip["take"] + 1,
                       line="Starting the replay…")

    def _clip_replayed(self, ok, folder, why=""):
        """The replay is over: draw the video from what it kept in *folder*."""
        cut, g, path = self._clip_cut, self._clip_game, self._clip_path
        self._clip_cut = None
        if self._clip_cancel.is_set():
            self._clip_set(state="", line="Stopped. No video was saved.", frac=None, **self._CLIP_IDLE)
            return
        if not ok:
            self._clip_set(state="failed", line=why, frac=None, **self._CLIP_IDLE)
            return
        clip, a = self._mr["clip"], cut.start_ms - g.start_ms
        self._clip_set(state="draw", line="Making the video…", frac=0.0, at_ms=a, speed=0.0, rec=False, again=False,
                       take=clip["take"] + 1, pic=self._clip_pic(folder) or clip["pic"])
        looks = os.path.join(folder, "drawn")
        said = [0.0, 0.0]

        def progress(frac):
            now = time.monotonic()
            if now - said[0] >= 0.4:
                speed = (frac - said[1]) * cut.seconds / (now - said[0]) if said[0] else 0.0
                said[:] = now, frac
                kw = dict(frac=frac, at_ms=int(a + frac * cut.seconds * 1000), speed=round(max(0.0, speed), 2))
                pic = self._clip_drawn(looks)
                self._post(lambda: None if self._clip_cancel.is_set() else
                           self._clip_set(**dict(kw, pic=pic or self._mr["clip"]["pic"])))

        def work():
            try:
                os.makedirs(looks, exist_ok=True)
                made = GC.compose(folder, g, path, self._clip_name(g), cancel=self._clip_cancel.is_set,
                                  progress=progress, preview=looks)
                warn = self._clip_warn(GC.parted(folder, g, cut), made)
                done = dict(state="done", line="Saved %s (%s)." % (os.path.basename(path), clock(made["seconds"])),
                            path=path, warn=warn, ver=os.stat(path).st_mtime_ns // 1000000)
            except GC.Cancelled:
                done = dict(state="", line="Stopped. No video was saved.")
            except (GC.ClipError, OSError, ValueError) as e:
                done = dict(state="failed", line="The video could not be made: %s" % e)
            shutil.rmtree(looks, ignore_errors=True)
            self._post(lambda: self._clip_set(**dict(self._CLIP_IDLE, frac=None, **done)))
        threading.Thread(target=work, daemon=True, name="pad-game-clip").start()

    @staticmethod
    def _clip_drawn(folder):
        """The newest whole picture of the video being drawn: the last one may still be on its way. Older ones go."""
        names = sorted(n for n in os.listdir(folder) if n.endswith(".jpg"))
        for n in names[:-6]:
            try:
                os.unlink(os.path.join(folder, n))
            except OSError:                         # the page is still reading it
                pass
        return os.path.join(folder, names[-2]) if len(names) > 1 else ""

    @staticmethod
    def _clip_warn(parted, made):
        said = []
        if parted:
            said.append("The replay scored differently from the machine: ball %d ended on %s there and on %s in the "
                        "video." % (parted[0], format(parted[1], ","), format(parted[2], ",")))
        if not made["sound"]:
            said.append("The video has no sound, because the game played none.")
        return " ".join(said)

    @rpc
    def mreplay_clip_stop(self):
        if not self._clip_busy():
            return False
        self._clip_cancel.set()
        self._clip_set(line="Stopping…", frac=None, stopping=True, rec=False, speed=0.0)
        if self._mr["clip"]["state"] == "replay":
            self._clip_halt()
        return True

    @rpc
    def mreplay_clip_open(self):
        from .shellx_common import open_in_default_app_or_warn
        path = (self._mr.get("clip") or {}).get("path")
        return open_in_default_app_or_warn(path) if path else False

    @rpc
    def mreplay_clip_folder(self):
        from .shellx_common import reveal_in_file_manager
        path = (self._mr.get("clip") or {}).get("path")
        if path:
            reveal_in_file_manager(path)
        return bool(path)
