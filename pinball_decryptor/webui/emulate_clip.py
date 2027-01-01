"""Save a video, on the Replay a machine game cards (PAD-2469): a stretch of the picked game as one .mp4.

The card's own replay runs once more, hidden, and keeps the picture, the sound and the lights of the stretch
(tools/spike2_emu/clipcap.py); :mod:`..core.game_clip` then draws them into the video. Shared by the Stern, Jersey Jack
and Spooky cards; each says how its replay is started (``_clip_begin``) and stopped (``_clip_halt``).

State: ``mreplay.clip`` of the card's namespace, one dict.
"""
import os
import re
import threading
import time

from ..core import game_clip as GC, play_stats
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

    #: how fast the replay gets to the stretch, and how long the rig takes to start, s (for the time estimate)
    _CLIP_LEAD, _CLIP_BOOT = 4.0, 120

    def _clip_pace(self, g):
        """How long the rig takes to start, s, and to film and draw one second of *g*, for the time estimate."""
        return self._CLIP_BOOT, 1.3

    def _clip_init(self):
        self._clip_cut = self._clip_game = None
        self._clip_cancel = threading.Event()
        self._mr["clip"] = None

    def _clip_offer(self, g):
        """The stretches of *g* the list shows."""
        self._clip_cuts = {c.key: c for c in GC.cuts(g)}
        rows = [dict(key=c.key, label=cut_label(c, g.players), at=(c.start_ms - g.start_ms) // 1000,
                     secs=int(c.seconds)) for c in self._clip_cuts.values()]
        boot, pace = self._clip_pace(g)
        self._mr["clip"] = dict(cuts=rows, length=int((g.end_ms - g.start_ms) // 1000), lead=self._CLIP_LEAD,
                                boot=boot, pace=pace, state="", line="", frac=None, path="", warn="")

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
            self._clip_set(state="failed", line=str(e), warn="", frac=None)
            return False
        path = self.window.ask_save("game_clip", "Save the video", initialfile=file_name(self._clip_name(g), cut),
                                    filetypes=[("MP4 video", "*.mp4")], defaultextension=".mp4")
        if not path:
            return False
        self._clip_cut, self._clip_game, self._clip_path = cut, g, os.path.normpath(path)
        self._clip_cancel.clear()
        self._clip_set(state="replay", line="Starting the replay…", frac=None, warn="", path="")
        if not self._clip_begin(cut):
            self._clip_set(state="failed", line=self._mr["why"] or "The replay could not start.")
            self._clip_cut = None
            return False
        return True

    def _clip_arg(self):
        """The replay runners' ``--clip`` value for the video being made, or "" when this is a plain replay."""
        c = self._clip_cut
        return "%d:%d" % (c.start_ms, c.end_ms) if c else ""

    def _clip_at(self, at_s):
        """The replay is *at_s* seconds into the game."""
        cut, g = self._clip_cut, self._clip_game
        if cut is None or (self._mr["clip"] or {}).get("state") != "replay":
            return
        a = (cut.start_ms - g.start_ms) / 1000.0
        if at_s < a:
            self._clip_set(line="Playing up to %s, where the video starts…" % clock(a), frac=None)
        else:
            self._clip_set(line="Recording: %s of %s" % (clock(min(cut.seconds, at_s - a)), clock(cut.seconds)),
                           frac=min(1.0, (at_s - a) / max(1.0, cut.seconds)))

    def _clip_replayed(self, ok, folder, why=""):
        """The replay is over: draw the video from what it kept in *folder*."""
        cut, g, path = self._clip_cut, self._clip_game, self._clip_path
        self._clip_cut = None
        if self._clip_cancel.is_set():
            self._clip_set(state="", line="Stopped. No video was saved.", frac=None)
            return
        if not ok:
            self._clip_set(state="failed", line=why, frac=None)
            return
        self._clip_set(state="draw", line="Making the video…", frac=0.0)
        said = [0.0]

        def progress(frac):
            now = time.monotonic()
            if now - said[0] >= 0.4:
                said[0] = now
                self._post(lambda: self._clip_set(frac=frac))

        def work():
            try:
                made = GC.compose(folder, g, path, self._clip_name(g), cancel=self._clip_cancel.is_set, progress=progress)
                warn = self._clip_warn(GC.parted(folder, g, cut), made)
                done = dict(state="done", line="Saved %s (%s)." % (os.path.basename(path), clock(made["seconds"])),
                            path=path, warn=warn)
            except GC.Cancelled:
                done = dict(state="", line="Stopped. No video was saved.")
            except (GC.ClipError, OSError, ValueError) as e:
                done = dict(state="failed", line="The video could not be made: %s" % e)
            self._post(lambda: self._clip_set(frac=None, **done))
        threading.Thread(target=work, daemon=True, name="pad-game-clip").start()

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
        if self._mr["clip"]["state"] == "replay":
            self._clip_set(line="Stopping…", frac=None)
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
