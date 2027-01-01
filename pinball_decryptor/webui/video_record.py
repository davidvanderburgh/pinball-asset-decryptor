"""PAD-2602: the Replace Video tab's "Record a clip" window.

A clip filmed with a webcam, or recorded from the screen, goes straight on to "Use part of a clip" (``clip_cut.py``),
where the user keeps the part that becomes the slot's replacement.  ``core/video_record.py`` does the filming.

The window is the tab's ``record`` key, open while that is set.  Its jobs run one after another on a thread of its own,
so a camera is never opened twice at a time.
"""

import os
import queue
import shutil
import threading
import time

from ..core import pad_temp, video_record as vr, voice_record
from .preview_audio import open_streams
from .tabs.base import rpc

PREF = "video_record"


class _Session:
    """What one open window has running."""

    def __init__(self, rel, project):
        self.rel, self.project = rel, project
        self.jobs = queue.Queue()
        self.feed = vr.Feed()
        self.closed = False
        self.wanted = 0                 # counts up with each job that makes the one before it pointless
        self.capture = self.mic = None  # mic: the recording's, or one that only listens, for its level
        self.sound = None               # the microphone picked: its name, '' the computer's own choice, None no sound
        self.heard = None               # time.monotonic() of the microphone's first sound
        self.dir = ""
        self.take = 0
        self._ending = threading.Lock()  # whoever comes second waits: the film is let go of when this returns

    def end_capture(self):
        with self._ending:
            cap, self.capture = self.capture, None
            if cap is not None:
                cap.stop()

    def end_mic(self):
        mic, self.mic = self.mic, None
        if mic is not None:
            mic.cancel()


class VideoRecordMixin:
    _rec = None

    # ------------------------------------------------------------------ plumbing
    def _rec_show(self, rec, **values):
        """Change what the window shows, from any thread."""
        def _put():
            if self._rec is rec:
                self.set(record={**(self.get("record") or {}), **values})
        self.ctx.loop.post(_put)

    def _rec_work(self, rec):
        while True:
            job = rec.jobs.get()
            if job is None or rec.closed:
                break
            try:
                job()
            except (vr.RecordError, voice_record.RecordError) as exc:
                self._rec_failed(rec, str(exc))
            except Exception as exc:                            # noqa: BLE001
                self._rec_failed(rec, str(exc) or exc.__class__.__name__)
        rec.feed.end()
        rec.end_capture()
        rec.end_mic()
        if rec.dir:
            shutil.rmtree(rec.dir, ignore_errors=True)

    def _rec_failed(self, rec, why):
        rec.end_capture()
        rec.end_mic()
        self._rec_show(rec, phase="off", error=why)

    def _rec_job(self, rec, job):
        """Queue *job(given_up)*; a newer one makes it give up."""
        rec.wanted += 1
        mine = rec.wanted

        def given_up():
            return rec.closed or rec.wanted != mine
        rec.jobs.put(lambda: given_up() or job(given_up))

    def _rec_level(self, peak):
        """A microphone's level for the window's bar, from its own thread."""
        self.ctx.bus.publish("video_mic_level", peak=round(peak, 4))

    def _rec_listen(self, rec):
        """Show the picked microphone's level before anything is recorded.  One that does not open shows none: Record
        is what says why."""
        rec.end_mic()
        if rec.closed or rec.sound is None or rec.capture is None:
            return
        try:
            rec.mic = voice_record.Recorder(rec.sound, on_level=lambda peak, _s: self._rec_level(peak), keep=False)
        except voice_record.RecordError:
            pass

    def _rec_keep(self, **values):
        self._remember_pref(PREF, {**(self._pref(PREF, dict) or {}), **values})

    # ------------------------------------------------------------------ the live picture
    def _rec_look(self, rec, kind, which, given_up, note=""):
        """Show the live picture of *which*, with nothing recorded."""
        rec.end_capture()
        self._rec_show(rec, phase="open", error=note)
        try:
            cap, which = vr.start(kind, which, rec.feed, given_up=given_up,
                                  on_end=lambda: self._rec_ended(rec, kind))
        except vr.RecordError:
            if given_up():
                return
            raise
        rec.capture = cap
        self._rec_show(rec, phase="live", **{kind: which})
        self._rec_listen(rec)

    def _rec_ended(self, rec, kind):
        """The camera or screen went away by itself."""
        cap = rec.capture
        if cap is None or rec.closed:
            return
        why = vr.ended_why(cap, kind)

        def _put():
            phase = (self.get("record") or {}).get("phase")
            if self._rec is rec and rec.capture is cap and phase != "save":     # saving: it has all it needs
                if phase == "rec":                                          # what was filmed until then is kept
                    self._rec_stop(why)
                else:
                    self._rec_job(rec, lambda _g: self._rec_failed(rec, why))
        self.ctx.loop.post(_put)

    def _rec_devices(self, rec, given_up):
        """List what there is, then show the one picked last."""
        rec.end_capture()
        rec.end_mic()                   # listing the microphones starts the sound system afresh
        self._rec_show(rec, phase="look", error="")
        cams = [{"id": c["id"], "name": c["name"]} for c in vr.cameras()]
        shown = [{"id": s["id"], "name": s["name"]} for s in vr.screens()]
        mics = [] if voice_record.why_not() else voice_record.inputs(refresh=not open_streams)
        was = self._pref(PREF, dict) or {}
        kind = "screen" if was.get("kind") == "screen" else "camera"

        def pick(some, one):
            ids = [x["id"] for x in some]
            return one if one in ids else (ids[0] if ids else "")
        values = {"cameras": cams, "screens": shown, "kind": kind, "camera": pick(cams, was.get("camera")),
                  "screen": pick(shown, was.get("screen")), "why_camera": "" if cams else vr.why_no_camera(),
                  "why_screen": "" if shown else (vr.why_no_screen() or "No screen was found to record."),
                  "mics": mics, "mic": was.get("mic") if was.get("mic") in ("", *mics) else None,
                  "sound": not voice_record.why_not()}
        for k, on in (("camera", True), ("screen", False)):         # a screen: you are in another window when it ends
            values["stop_" + k] = was.get("stop_" + k) if isinstance(was.get("stop_" + k), bool) else on
        if given_up():
            return
        rec.sound = values["mic"]
        there = bool(values[kind])
        self._rec_show(rec, **values, phase="open" if there else "off")
        if there:
            self._rec_look(rec, kind, values[kind], given_up)

    # ------------------------------------------------------------------ the page's calls
    @rpc
    def record_open(self, rel):
        """The window for the slot *rel*: True when it opened."""
        if not rel or rel not in self._by_rel or not self._cc_offered():
            return False
        self.record_close()
        self.clipcut_close()
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        size, stock = self._cc_slot(rel)[:2]
        rec = self._rec = _Session(rel, self._cc_project())
        self._rec_n = getattr(self, "_rec_n", 0) + 1
        self.set(record={"id": self._rec_n, "rel": rel, "slot": os.path.splitext(os.path.basename(rel))[0], "stock": stock,
                         "sw": size[0], "sh": size[1], "kind": "camera", "phase": "look", "error": "", "count": 0,
                         "cameras": [], "screens": [], "camera": "", "screen": "", "why_camera": "", "why_screen": "",
                         "mics": [], "mic": None, "sound": False, "longest": vr.LONGEST, "stops": 0, "full": False,
                         "can_stop": vr.SHORTEST <= stock <= vr.LONGEST, "stop_camera": True, "stop_screen": False})
        threading.Thread(target=self._rec_work, args=(rec,), daemon=True, name="pad-video-record-jobs").start()
        self._rec_job(rec, lambda given_up: self._rec_devices(rec, given_up))
        return True

    def _rec_idle(self):
        """The open session, when it is not recording or saving."""
        return self._rec if self._rec and (self.get("record") or {}).get("phase") in ("look", "open", "live", "off") else None

    @rpc
    def record_look(self):
        """Look for cameras again."""
        rec = self._rec_idle()
        if rec is None:
            return False
        self._rec_job(rec, lambda given_up: self._rec_devices(rec, given_up))
        return True

    @rpc
    def record_source(self, kind, which=""):
        """Show the camera or screen *which* ('' the one picked last)."""
        rec, st = self._rec_idle(), self.get("record") or {}
        if rec is None or st["phase"] == "look" or kind not in ("camera", "screen"):
            return False
        ids = [x["id"] for x in st["cameras" if kind == "camera" else "screens"]]
        which = which if which in ids else st[kind]
        self._rec_keep(kind=kind, **({kind: which} if which else {}))
        self.set(record={**st, "kind": kind, kind: which, "error": "", "phase": "open" if which else "off"})

        def job(given_up):
            if which:
                self._rec_look(rec, kind, which, given_up)
            else:
                rec.end_capture()
        self._rec_job(rec, job)
        return True

    @rpc
    def record_mic(self, mic=None):
        """Pick a microphone (as :meth:`record_start`'s) and show its level."""
        rec, st = self._rec_idle(), self.get("record") or {}
        if rec is None or st["phase"] == "look":
            return False
        self._rec_keep(mic=mic)
        rec.sound = None if mic is None else str(mic)
        self.set(record={**st, "mic": mic})
        rec.jobs.put(lambda: self._rec_listen(rec))         # not _rec_job: a camera that is opening goes on opening
        return True

    @rpc
    def record_to_slot(self, on):
        """Whether a recording stops at the length of the slot's own clip; remembered for webcam and screen apart."""
        rec, st = self._rec_idle(), self.get("record") or {}
        if rec is None or st["phase"] == "look":
            return False
        key = "stop_" + st["kind"]
        self._rec_keep(**{key: bool(on)})
        self.set(record={**st, key: bool(on)})
        return True

    @rpc
    def record_start(self, mic=None):
        """Count down and record; *mic* is a microphone's name, '' the computer's own choice, None no sound."""
        rec, st = self._rec_idle(), self.get("record") or {}
        if rec is None or st["phase"] != "live":
            return False
        kind, which = st["kind"], st[st["kind"]]
        self._rec_keep(mic=mic)
        rec.sound = None if mic is None else str(mic)
        stops = st["stock"] if st["can_stop"] and st["stop_" + kind] else 0
        self.set(record={**st, "phase": "ready", "mic": mic, "error": "", "count": vr.COUNT, "stops": stops, "full": False})

        def job(given_up):
            opened = getattr(rec.capture, "opened", None)
            rec.end_capture()
            rec.end_mic()
            if mic is not None:
                rec.heard = None

                def on_level(peak, seconds):
                    if rec.heard is None:
                        rec.heard = time.monotonic() - seconds
                    self._rec_level(peak)
                rec.mic = voice_record.Recorder(str(mic), on_level=on_level, longest=vr.MIC_LONGEST)
            rec.dir = rec.dir or pad_temp.mkdtemp(prefix="pad-record-")
            rec.take += 1
            film = os.path.join(rec.dir, "take-%d.nut" % rec.take)
            try:
                rec.capture, _id = vr.start(kind, which, rec.feed, film, given_up=given_up, again=opened,
                                            on_end=lambda: self._rec_ended(rec, kind), length=stops or None)
            except vr.RecordError:
                if given_up():
                    return
                raise
            threading.Thread(target=self._rec_clock, args=(rec, rec.capture, stops or vr.LONGEST), daemon=True, name="pad-video-record-clock").start()
        self._rec_job(rec, job)
        return True

    def _rec_clock(self, rec, cap, length):
        """Count down with the film, then end it after *length* seconds."""
        def there():
            return rec.capture is cap and not rec.closed

        def until(t):
            while there():
                left = cap.began + t - time.monotonic()
                if left <= 0:
                    return True
                time.sleep(min(left, 0.1))
            return False

        def show(**values):
            def _put():                         # Stop may have been pressed since
                st = self.get("record") or {}
                if self._rec is rec and rec.capture is cap and st.get("phase") in ("ready", "count"):
                    self.set(record={**st, **values})
            self.ctx.loop.post(_put)
        for n in range(vr.COUNT):
            if not until(n):
                return
            show(phase="count", count=vr.COUNT - n)
        if not until(vr.COUNT):
            return
        show(phase="rec")
        if until(vr.COUNT + length):
            self.ctx.loop.post(lambda: self._rec is rec and rec.capture is cap and self._rec_stop(full=True))

    @rpc
    def record_stop(self):
        """Stop recording and go on to the part to keep.  During the countdown: go back to the live picture."""
        return self._rec_stop()

    def _rec_stop(self, why="", full=False):
        rec, st = self._rec, self.get("record") or {}
        if rec is None or st.get("phase") not in ("ready", "count", "rec"):
            return False
        kind, which = st["kind"], st[st["kind"]]
        if st["phase"] != "rec":
            def back(given_up):
                rec.end_mic()
                self._rec_look(rec, kind, which, given_up)
            self.set(record={**st, "phase": "open"})
            self._rec_job(rec, back)
            return True
        ended = time.monotonic()
        self.set(record={**st, "phase": "save", "full": full})

        def job(given_up):
            cap = rec.capture
            if full:                                            # its last pictures may still be on their way
                cap.wait_full(lambda: rec.closed)
            rec.end_capture()
            if ended - cap.began - vr.COUNT < vr.SHORTEST:
                rec.end_mic()
                return self._rec_look(rec, kind, which, given_up, "That was too short to keep. Record it again.")
            sound, note = "", why
            mic, rec.mic = rec.mic, None
            if mic is not None:
                sound = os.path.join(rec.dir, "take-%d.wav" % rec.take)
                try:
                    mic.stop(sound)
                except voice_record.RecordError as exc:         # the picture is still good
                    sound, note = "", " ".join(t for t in (why, "This recording has no sound. %s" % exc) if t)
            path = vr.finish(cap.film, rec.project, sound, cap.began + vr.COUNT - (rec.heard or cap.began))
            os.remove(cap.film)

            def _done():
                if self._rec is not rec or not self._cc_there({"rel": rec.rel, "project": rec.project}):
                    self._cc_drop(path)
                    if self._rec is rec:
                        self.record_close()
                    return
                self.record_close()
                self._cc_start(rec.rel, path, own=path, note=note)
            self.ctx.loop.post(_done)
        self._rec_job(rec, job)
        return True

    @rpc
    def record_close(self):
        """The window closed: the camera and the microphone go off."""
        rec, self._rec = self._rec, None
        if rec is not None:
            rec.closed = True
            rec.jobs.put(None)
            self.set(record=None)
        return True

    def _rec_quit(self):
        """The app is closing: the camera goes off before it does."""
        rec = self._rec
        self.record_close()
        if rec is not None:
            rec.end_capture()
            rec.end_mic()

    def record_frame(self, seq, timeout):
        """The page server's: the next live picture (``Feed.frame``)."""
        rec = self._rec
        return rec.feed.frame(seq, timeout) if rec is not None else None
