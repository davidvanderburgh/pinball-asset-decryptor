"""PAD-2313: the Replace Audio tab's "Use part of a song" window.

A song is read into a scratch file, the user keeps a stretch of it, and that is the sound's replacement
(``core/song_cut.py``).  The song itself is never changed.

The window is the tab's ``song_cut`` key, open while that is set (PAD-2391).  It was ``cut``, which is also the
"Cut to the original's length" box: every scan that finished set the box and so shut the window.
"""

import os
import shutil
import threading

from ..core import pad_temp
from .tabs.base import rpc


class SongCutMixin:
    _cut = None                         # the open window's things, or None

    def _cut_show(self, **values):
        got = dict(self.get("song_cut") or {})
        got.update(values)
        self.set(song_cut=got)

    def _cut_project(self):
        return self._scan_dir or self._assets()

    def _cut_ask(self, rel):
        from .tabs.audio import _AUDIO_FILETYPES
        path = self._ask_path("open", "audio_replacement", "Choose a song for %s" % rel, filetypes=_AUDIO_FILETYPES)
        if isinstance(path, (list, tuple)):
            path = path[0] if path else ""
        return path or ""

    def _cut_read(self, path):
        """Read the song *path* on a thread and show it with the handles on the part to start with."""
        from ..core import song_cut
        cut = self._cut
        was = song_cut.find(cut["project"], path)
        source = was["source"] if was else path
        cut["n"] += 1
        n = cut["n"]
        wav = os.path.join(cut["dir"], "song-%d.wav" % n)
        before = cut["job"]
        self._cut_show(busy=True, error="", name=os.path.basename(source), beats=None)

        def _gone():
            return self._cut is not cut or cut["n"] != n

        def _run():
            out = {"error": "", "song": None}
            if before is not None:                              # still looking for the last song's beat: it stops now
                before.join()
            try:
                if not song_cut.decode(source, wav, cancelled=_gone):
                    return
                total = song_cut.seconds(wav)
                start, end = (was["start"], min(total, was["end"])) if was else (0.0, min(total, cut["stock"] or total))
                out["song"] = {"id": n, "path": wav, "seconds": total, "start": start, "end": end}
            except Exception as exc:                            # noqa: BLE001
                out["error"] = str(exc) or exc.__class__.__name__

            def _done():
                if self._cut is not cut:
                    return
                if out["song"]:
                    cut["song"], cut["source"] = out["song"], source
                self._cut_show(busy=False, **out)
            self._after(0, _done)
            if out["song"]:
                self._cut_beats(n, wav, _gone)
        cut["job"] = threading.Thread(target=_run, daemon=True, name="pad-audio-cut")
        cut["job"].start()

    def _cut_beats(self, n, wav, gone):
        """Find the beats of song *n*, which the window shows already, for the handles to land on (PAD-2728)."""
        try:
            from ..core import song_beats
            at = song_beats.beats(wav, cancelled=gone)
        except Exception:                                       # noqa: BLE001 - a song without beats can be cut too
            at = []

        def _done():
            if not gone():
                self._cut_show(beats={"id": n, "at": at})
        self._after(0, _done)

    @rpc
    def cut_open(self, rel):
        """The window for the sound *rel*, on its replacement or else on a file the user picks: what it opens with,
        or None."""
        if not rel or rel not in self._by_rel:
            return None
        self.cut_close()
        self._cancel_select_job()
        self.stop_all_preview_playback()
        path = self._open_target(rel, "rep") or self._cut_ask(rel)
        if not path or rel not in self._by_rel:
            return None
        slot = self._by_rel[rel]
        self._cut = {"rel": rel, "project": self._cut_project(), "dir": pad_temp.mkdtemp(prefix="pad-songcut-"), "n": 0,
                     "stock": float(slot.duration or 0), "song": None, "source": "", "job": None}
        data = {"rel": rel, "slot": os.path.splitext(os.path.basename(rel))[0], "stock": self._cut["stock"],
                "limit": self._compute_preview_limit(rel, float("inf"))}
        self.set(song_cut={**data, "busy": False, "error": "", "name": "", "song": None, "beats": None})
        self._cut_read(path)
        return data

    @rpc
    def cut_pick(self):
        """Another song, picked from inside the window."""
        cut = self._cut
        if cut is None or (self.get("song_cut") or {}).get("busy"):
            return False
        path = self._cut_ask(cut["rel"])
        if not path or self._cut is not cut:
            return False
        self._cut_read(path)
        return True

    @rpc
    def cut_use(self, start, end):
        """The part *start* to *end* (seconds) of the song is the sound's replacement: True, or why not."""
        from ..core import song_cut
        cut = self._cut
        if not cut or not cut["song"] or cut["rel"] not in self._by_rel or cut["project"] != self._cut_project():
            return "That sound is not in the list any more. Close this and pick it again."
        try:
            path = song_cut.save(cut["song"]["path"], float(start), float(end), cut["project"], cut["source"])
        except song_cut.CutError as exc:
            return str(exc)
        except OSError as exc:
            return "The part could not be saved in the project folder: %s" % (exc.strerror or exc)
        self.cut_close()
        self._assign_file(cut["rel"], path)
        return True

    @rpc
    def cut_close(self):
        """The window closed: stop reading, and drop the scratch copy."""
        cut, self._cut = self._cut, None
        if cut is None:
            return True
        self.set(song_cut=None)

        def _run():
            if cut["job"] is not None:
                cut["job"].join()
            shutil.rmtree(cut["dir"], ignore_errors=True)
        threading.Thread(target=_run, daemon=True, name="pad-audio-cut-end").start()
        return True
