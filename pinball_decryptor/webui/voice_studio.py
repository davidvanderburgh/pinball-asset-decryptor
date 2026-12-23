"""PAD-2284 Voice studio: the Replace Audio tab's dialog that makes a callout.

Type a line and a voice on this computer speaks it (``core/voice_tts.py``), or record one (``core/voice_record.py``);
keep the part between the handles, and it is the sound's replacement (``core/voice_takes.py``).

The dialog's state is the tab's ``voice`` key; ``voice_level`` events carry the microphone's level while it records.
"""

import os
import shutil
import threading

from ..core import pad_temp
from .tabs.base import rpc

_KINDS = ("type", "record")


class VoiceStudioMixin:
    _vs = None                          # the open dialog's things, or None

    def _vs_show(self, **values):
        got = dict(self.get("voice") or {})
        got.update(values)
        self.set(voice=got)

    def _vs_job(self, busy, work):
        """Run *work(vs)* on a thread, with the dialog saying *busy*.  What it returns is shown, unless the dialog was
        closed meanwhile; an error is shown as its sentence."""
        vs = self._vs
        if vs is None or (self.get("voice") or {}).get("busy"):
            return False
        self._vs_show(busy=busy, error="")

        def _run():
            try:
                out = work(vs)
            except Exception as exc:                            # noqa: BLE001
                out = {"error": str(exc) or exc.__class__.__name__}
            self._after(0, lambda: self._vs is vs and self._vs_show(busy="", **(out or {})))
        threading.Thread(target=_run, daemon=True, name="pad-audio-voice").start()
        return True

    def _vs_take(self, vs, kind, path, **more):
        """*path* is the dialog's take now, with the handles around what is said in it."""
        from ..core import voice_takes
        start, end = voice_takes.even_out(path)
        samples, rate = voice_takes.read_wav(path)
        old = vs["takes"].get(kind)
        vs["n"] += 1
        vs["takes"][kind] = dict(more, id=vs["n"], path=path, seconds=len(samples) / float(rate),
                                 start=round(start, 3), end=round(end, 3))
        if old:
            try:
                os.remove(old["path"])
            except OSError:                                     # still playing: it goes with the folder
                pass
        return {"takes": dict(vs["takes"])}

    @staticmethod
    def _vs_file(vs, kind):
        vs["files"] += 1
        return os.path.join(vs["dir"], "%s-%d.wav" % (kind, vs["files"]))

    @rpc
    def voice_open(self, rel):
        """The dialog for the sound *rel*: what it opens with, or None."""
        if not rel or rel not in self._by_rel:
            return None
        from ..core import voice_tts
        self.voice_close()
        self._cancel_select_job()
        self.stop_all_preview_playback()
        self._vs = {"rel": rel, "dir": pad_temp.mkdtemp(prefix="pad-voice-"), "takes": {}, "n": 0, "files": 0,
                    "speaker": None, "recorder": None, "stop": False}
        self.set(voice={"busy": "", "error": "", "takes": {},
                        "download": 0 if voice_tts.why_not() else sum(p.size for p in voice_tts.missing())})
        slot = self._by_rel[rel]
        pref = self._pref("voice_studio", dict) or {}
        voices = [{"value": v, "label": "%s (%s)" % (name, what)} for v, name, what in voice_tts.VOICES]
        return {"rel": rel, "name": os.path.splitext(os.path.basename(rel))[0],
                "stock": float(slot.duration or 0),
                "limit": self._compute_preview_limit(rel, float("inf")),
                "voices": voices, "why_type": voice_tts.why_not(), "max": voice_tts.MAX_TEXT,
                "kind": pref.get("kind") if pref.get("kind") in _KINDS else "type",
                "voice": pref.get("voice") if pref.get("voice") in {v["value"] for v in voices}
                else voice_tts.DEFAULT_VOICE,
                "speed": pref.get("speed") if isinstance(pref.get("speed"), (int, float)) else 1.0,
                "input": str(pref.get("input") or "")}

    @rpc(loop=False)
    def voice_inputs(self):
        """The microphones, or why none can be used."""
        from ..core import voice_record
        why = voice_record.why_not()
        from .preview_audio import open_streams
        vs = self._vs
        busy = vs is None or vs["recorder"] is not None or bool(open_streams)
        return {"why": why, "names": [] if why else voice_record.inputs(refresh=not busy)}

    def _vs_keep(self, **values):
        self._remember_pref("voice_studio", dict(self._pref("voice_studio", dict) or {}, **values))

    @rpc
    def voice_fetch(self):
        """Download the voice."""
        from ..core import payloads, voice_tts
        if self._vs is None:
            return False
        self._vs["stop"] = False
        shown = [-1]

        def work(vs):
            def tick(done, total):
                pct = done * 100 // max(1, total)
                if pct != shown[0]:
                    shown[0] = pct
                    self._after(0, lambda: self._vs is vs and self._vs_show(percent=pct))
            try:
                voice_tts.fetch(tick, cancelled=lambda: vs["stop"] or self._vs is not vs,
                                log=lambda t: self._after(0, lambda: self.log(t)))
            except payloads.DownloadCancelled:
                pass
            return {"percent": 0, "download": sum(p.size for p in voice_tts.missing())}
        return self._vs_job("fetch", work)

    @rpc
    def voice_fetch_stop(self):
        if self._vs is not None:
            self._vs["stop"] = True
        return True

    @rpc
    def voice_say(self, text, voice, speed=1.0):
        """Speak *text*."""
        self._vs_keep(kind="type", voice=voice, speed=float(speed or 1))

        def work(vs):
            from ..core import voice_tts
            if vs["speaker"] is None:
                vs["speaker"] = voice_tts.Speaker()
            if self._vs is not vs:                              # closed since: nothing would close this one
                vs["speaker"].close()
                return None
            path = self._vs_file(vs, "type")
            try:
                got = vs["speaker"].say(text, voice, speed, path)
            except voice_tts.VoiceError as exc:
                return {"error": str(exc), "download": sum(p.size for p in voice_tts.missing())}
            return self._vs_take(vs, "type", path, guessed=got["guessed"])
        return self._vs_job("say", work)

    @rpc
    def voice_record_start(self, name=""):
        """Record from the microphone *name* ('' the system's own choice)."""
        self._vs_keep(kind="record", input=str(name or ""))
        vs = self._vs
        if vs is None or vs["recorder"] is not None:
            return False

        def work(vs):
            from ..core import voice_record
            rec = voice_record.Recorder(
                str(name or ""), on_level=lambda peak, sec: self._publish("voice_level", peak=round(peak, 3),
                                                                          seconds=round(sec, 2)),
                on_full=lambda: self._after(0, self.voice_record_stop))
            vs["recorder"] = rec
            if self._vs is not vs:
                rec.cancel()
            return {"recording": True}
        return self._vs_job("mic", work)

    @rpc
    def voice_record_stop(self):
        vs = self._vs
        if vs is None or vs["recorder"] is None:
            return False

        def work(vs):
            rec, vs["recorder"] = vs["recorder"], None
            self._after(0, lambda: self._vs is vs and self._vs_show(recording=False))
            path = self._vs_file(vs, "record")
            got = rec.stop(path)
            return self._vs_take(vs, "record", path, clipped=got["clipped"])
        return self._vs_job("keep", work)

    @rpc
    def voice_use(self, kind, start, end):
        """The part *start* to *end* (seconds) of the take is the sound's replacement: True, or why not."""
        vs = self._vs
        take = vs["takes"].get(kind) if vs else None
        if not take or vs["rel"] not in self._by_rel:
            return "That sound is not in the list any more. Close this and pick it again."
        from ..core import voice_takes
        project = self._scan_dir or self._assets()
        try:
            path = voice_takes.save(take["path"], float(start), float(end), project,
                                    os.path.splitext(os.path.basename(vs["rel"]))[0])
        except ValueError as exc:
            return str(exc)
        except OSError as exc:
            return "The take could not be saved in the project folder: %s" % (exc.strerror or exc)
        rel = vs["rel"]
        self.voice_close()
        self._assign_file(rel, path)
        return True

    @rpc
    def voice_close(self):
        """The dialog closed: end the voice, the microphone and any download, and drop what was not used."""
        vs, self._vs = self._vs, None
        if vs is None:
            return True
        self.set(voice=None)

        def _run():
            if vs["recorder"] is not None:
                vs["recorder"].cancel()
            if vs["speaker"] is not None:
                vs["speaker"].close()
            shutil.rmtree(vs["dir"], ignore_errors=True)
        threading.Thread(target=_run, daemon=True, name="pad-audio-voice-end").start()
        return True
