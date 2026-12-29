"""PAD-2667: the Replace Video tab's "Cutting room" window.

The user puts parts of films, clips and pictures after each other, with cuts or fades between them and words over them,
and the clip they make is the slot's replacement (``core/cutting_room.py``).  The files themselves are never changed.

The window is the tab's ``cut_room`` key, open while that is set.  The page changes the parts and sends all of them after
every change (:meth:`room_change`); ``seq`` counts up when they were changed here, and the page takes them over then.
What was not used yet is kept in the project, for each slot.
"""

import os
import threading
import time

from ..core import cutting_room, film_draft, still_clip, video
from ..core.video_slots import pristine_slot
from . import video_helpers as vh
from .tabs.base import rpc

QUIET = 0.4                             # seconds without a change before the preview is made again
CELLS = 3                               # pictures in a part's block
_GONE = "That clip is not in the list any more. Close this and pick it again."


class CuttingRoomMixin:
    _cr = None                          # the open window's job, or None

    def _cr_show(self, **values):
        self.set(cut_room=dict(self.get("cut_room") or {}, **values))

    def _cr_run(self, job, name, work):
        """Run *work* on a thread.  What it returns is called on the app's loop, unless the window has closed by then."""
        def _run():
            done = work()
            if done is not None:
                self.ctx.loop.post(lambda: self._cr is job and done())
        threading.Thread(target=_run, daemon=True, name="pad-cutting-room-" + name).start()

    # ---------------------------------------------------------------- open and close
    @rpc
    def room_open(self, rel, fmt="mp4"):
        """The window for the slot *rel*: on the work not used yet, or on the parts its replacement was made from, or
        else with its replacement as the first part."""
        if not rel or rel not in self._by_rel or not self._cc_offered():
            return False
        self.room_close()
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        size, stock, alpha = self._cc_slot(rel)
        slot = pristine_slot(self._by_rel[rel], self._stock_path(rel))
        info = slot.info or video.detect_video_info(slot.abs_path)
        own = slot.stock_path or slot.abs_path
        fps = float(getattr(info, "fps", 0) or 0) or (video.base_fps(own) if info and not video.backend_for(own) else 0)
        rate = float(still_clip.shape(size, fps, 1, (16, 9))[2])
        fit = self._cc_fit(rel, stock)
        rep, project = self._open_target(rel, "rep"), self._cc_project()
        job = self._cr = {"rel": rel, "project": project, "slot": size, "fps": fps, "alpha": alpha, "fmt": fmt,
                          "room": fit["seconds"] or stock or 5.0, "facts": {}, "recipe": {"v": 1, "parts": []}, "was": None,
                          "seq": 0, "run": 0, "part": 0, "pics": {}, "saving": False,
                          "name": os.path.splitext(os.path.basename(rel))[0]}
        self.set(cut_room={"rel": rel, "slot": job["name"], "stock": stock, "sw": size[0], "sh": size[1], "fit": fit, "rate": rate,
                           "seq": 0, "parts": [], "pick": 0, "sources": {}, "pics": {}, "busy": True, "error": "", "saving": False,
                           "pct": 0, "play": {"path": "", "busy": False, "error": ""}, "clip": None})

        def _read():
            made = cutting_room.find(project, rep) if rep else None
            kept = cutting_room.draft(project, rel)
            recipe, facts, why = kept or made, {}, ""
            if recipe is None and rep:
                try:
                    facts[rep] = cutting_room.read(rep)
                    recipe = {"parts": cutting_room.new_parts([rep], facts, size, job["room"])}
                except Exception as exc:                        # noqa: BLE001 - said, and the window is empty
                    why = str(exc) or exc.__class__.__name__
            for part in [*(recipe or {}).get("parts", ()), *(made or {}).get("parts", ())]:
                self._cr_read(part["source"], facts)
            if made:
                job["was"] = cutting_room.clean(made, size, facts.get)
            film_draft.trim_cache()

            def _done():
                job["facts"].update(facts)
                self._cr_show(busy=False, error=why)
                self._cr_take(job, recipe or {"parts": []}, 0, keep=bool(kept))
            return _done
        self._cr_run(job, "open", _read)
        return True

    @staticmethod
    def _cr_read(source, facts):
        """Put what there is to know of *source* in *facts*; None when it is gone or cannot be read."""
        if source not in facts:
            try:
                facts[source] = cutting_room.read(source)
            except Exception:                                   # noqa: BLE001 - the page names the file and asks for it
                facts[source] = None

    @rpc
    def room_close(self):
        """The window closed: whatever it was doing stops.  Its parts are kept for the next time."""
        job, self._cr = self._cr, None
        if job is not None:
            self.set(cut_room=None)
        return True

    def _cr_ready(self):
        job, shown = self._cr, self.get("cut_room") or {}
        return job if job is not None and not shown.get("busy") and not job["saving"] else None

    # ---------------------------------------------------------------- the parts
    def _cr_take(self, job, recipe, pick, keep=True):
        """The parts were changed here: show them, with the part *pick* (an id, or 0) picked."""
        job["seq"] += 1
        self._cr_have(job, recipe, keep)
        self._cr_show(seq=job["seq"], pick=pick, parts=job["recipe"]["parts"], sources=self._cr_sources(job))

    @staticmethod
    def _cr_sources(job):
        out = {}
        for part in job["recipe"]["parts"]:
            source, about = part["source"], job["facts"].get(part["source"])
            out[source] = {"name": os.path.basename(source), "missing": about is None,
                           **({k: about[k] for k in ("w", "h", "seconds", "sound", "ver")} if about else {})}
        return out

    def _cr_have(self, job, recipe, keep=True):
        """Take *recipe* over, keep it in the project, and make its pictures and its preview again."""
        job["recipe"] = cutting_room.clean(recipe, job["slot"], job["facts"].get)
        if keep:
            try:
                same = job["was"] is not None and job["was"] == job["recipe"]
                cutting_room.save_draft(job["project"], job["rel"], None if same else job["recipe"])
            except OSError as exc:
                self._cr_show(error="Your parts could not be kept in the project folder: %s" % (exc.strerror or exc))
        job["run"] += 1
        run, parts, facts = job["run"], job["recipe"]["parts"], dict(job["facts"])
        stale = lambda: self._cr is not job or job["run"] != run        # noqa: E731
        whole = bool(parts) and all(facts.get(p["source"]) for p in parts)
        self._cr_show(play=dict((self.get("cut_room") or {}).get("play") or {}, busy=whole, error="", **({} if parts else {"path": ""})))

        def _pictures():
            for part in parts:
                about = facts.get(part["source"])
                key = (part["source"], part["start"], part["end"], tuple(part["box"] or ()))
                if about is None or job["pics"].get(part["id"], (None,))[0] == key:
                    continue
                if stale():
                    return
                try:
                    got = cutting_room.pictures(part, about, CELLS, stale)
                except Exception:                               # noqa: BLE001 - a block without pictures still works
                    got = []
                if stale():
                    return
                job["pics"][part["id"]] = (key, got)
                self.ctx.loop.post(lambda: self._cr is job and self._cr_show(pics={str(k): v[1] for k, v in job["pics"].items()}))

        def _preview():
            until = time.monotonic() + (QUIET if run > 1 else 0)
            while time.monotonic() < until:
                time.sleep(0.05)
                if stale():
                    return None
            path, why = "", ""
            try:
                path = cutting_room.preview(parts, facts, job["slot"], job["fps"], job["fmt"], stale)
            except Exception as exc:                            # noqa: BLE001
                why = str(exc) or exc.__class__.__name__
            return lambda: stale() or self._cr_show(play={"path": path or "", "busy": False, "error": why})
        if parts:
            self._cr_run(job, "pictures", _pictures)
        if whole:
            self._cr_run(job, "preview", _preview)

    @rpc
    def room_change(self, parts):
        """The page changed the parts: all of them, in their order."""
        job = self._cr_ready()
        if job is None:
            return False
        parts = [p for p in parts if isinstance(p, dict) and p.get("source") in job["facts"]]      # only files picked here
        self._cr_have(job, {"parts": parts})
        self._cr_show(parts=job["recipe"]["parts"], sources=self._cr_sources(job))
        return True

    def _cr_ask(self, multiple):
        title = "Choose films, clips or pictures" if multiple else "Choose a film, a clip or a picture"
        got = self.window.ask_open("video_replacement", title, vh.PICK_OR_PICTURE_FILETYPES, multiple=multiple)
        got = [got] if isinstance(got, str) else list(got or ())
        return [os.path.normpath(p) for p in got if p]

    @rpc
    def room_add(self, after=0):
        """More parts, picked or dropped, after the part *after* (its id) or at the end."""
        job = self._cr_ready()
        if job is None:
            return False
        room = cutting_room.MOST - len(job["recipe"]["parts"])
        if room <= 0:
            self._cr_show(error="A clip can have %d parts." % cutting_room.MOST)
            return False
        paths = self._cr_ask(True)
        if not paths or self._cr is not job:
            return False
        more = len(paths) > room
        self._cr_show(busy=True, error="")

        def _read():
            facts, good, wrong = {}, [], []
            for path in paths[:room]:
                try:
                    facts[path] = cutting_room.read(path)
                    good.append(path)
                except Exception as exc:                        # noqa: BLE001
                    wrong.append("%s: %s" % (os.path.basename(path), str(exc) or exc.__class__.__name__))

            def _done():
                job["facts"].update(facts)
                if more:
                    wrong.append("A clip can have %d parts. The files after that were left out." % cutting_room.MOST)
                self._cr_show(busy=False, error=" ".join(wrong))
                if not good:
                    return
                parts = list(job["recipe"]["parts"])
                rate = still_clip.shape(job["slot"], job["fps"], 1, (16, 9))[2]
                left = job["room"] - float(cutting_room.lengths(parts, rate)[2] / rate)
                new = cutting_room.new_parts(good, job["facts"], job["slot"], left, max([p["id"] for p in parts] + [0]) + 1)
                at = next((i + 1 for i, p in enumerate(parts) if p["id"] == after), len(parts))
                self._cr_take(job, {"parts": parts[:at] + new + parts[at:]}, new[0]["id"])
            return _done
        self._cr_run(job, "add", _read)
        return True

    @rpc
    def room_find(self, part_id):
        """The file of the part *part_id* is gone: the user shows where it is now, or picks another one for it."""
        job = self._cr_ready()
        part = job and next((p for p in job["recipe"]["parts"] if p["id"] == part_id), None)
        if not part:
            return False
        got = self._cr_ask(False)
        if not got or self._cr is not job:
            return False
        path, gone = got[0], part["source"]
        self._cr_show(busy=True, error="")

        def _read():
            facts, why = {}, ""
            try:
                facts[path] = cutting_room.read(path)
            except Exception as exc:                            # noqa: BLE001
                why = str(exc) or exc.__class__.__name__

            def _done():
                self._cr_show(busy=False, error=why)
                if not why:
                    job["facts"].update(facts)
                    self._cr_take(job, {"parts": [dict(p, source=path) if p["source"] == gone else p
                                                  for p in job["recipe"]["parts"]]}, part_id)
            return _done
        self._cr_run(job, "find", _read)
        return True

    # ---------------------------------------------------------------- one part, to trim and crop it
    @rpc
    def room_part(self, part_id):
        """Show the file of the part *part_id* with the handles and the box.  Of a film, a stretch around the part."""
        job = self._cr_ready()
        part = job and next((p for p in job["recipe"]["parts"] if p["id"] == part_id), None)
        about = part and job["facts"].get(part["source"])
        if not about:
            return False
        job["part"] += 1
        n, source = job["part"], part["source"]
        stale = lambda: self._cr is not job or job["part"] != n         # noqa: E731
        self._cr_show(clip={"pid": part_id, "source": source, "busy": True, "error": ""})

        def _read():
            clip = {"id": n, "pid": part_id, "source": source, "w": about["w"], "h": about["h"], "busy": False, "error": "",
                    "proxy": None, "proxy_err": "", "proxy_busy": False, "at": 0.0, "film": 0, "ver": about["ver"]}
            try:
                if about["kind"] == "picture":
                    clip.update(path=cutting_room.whole_picture(source, about), picture=True)
                elif about["seconds"] <= cutting_room.SCENE_OF:
                    clip.update(path=source, seconds=about["seconds"], facts=vh.media_facts(source)[1])
                else:
                    first = max(0.0, part["start"] - cutting_room.AROUND)
                    last = min(about["seconds"], part["end"] + cutting_room.AROUND)
                    path = cutting_room.scene(source, about, first, last - first, job["fmt"], stale)
                    if path is None:
                        return None
                    clip.update(path=path, proxy=path, at=first, film=about["seconds"], ver="%s-%d" % (about["ver"], n),
                                seconds=video.probe_video_duration(path) or last - first, facts=vh.media_facts(path)[1])
            except Exception as exc:                            # noqa: BLE001
                clip["error"] = str(exc) or exc.__class__.__name__
            return lambda: stale() or self._cr_show(clip=clip)
        self._cr_run(job, "part", _read)
        return True

    @rpc
    def room_proxy(self, clip_id, fmt="mp4"):
        """The page cannot play the part's clip as it is: make it a copy to look at."""
        clip = (self.get("cut_room") or {}).get("clip")
        if not clip or clip.get("id") != clip_id or clip["proxy"] or clip["proxy_busy"]:
            return False

        def _put(fields):
            now = (self.get("cut_room") or {}).get("clip")
            if now and now.get("id") == clip_id:
                self._cr_show(clip={**now, **fields})
        _put({"proxy_busy": True, "proxy_err": ""})
        self._proxy_async(clip["path"], fmt, lambda fields: self.ctx.loop.post(_put, fields))
        return True

    # ---------------------------------------------------------------- using it
    @rpc
    def room_use(self):
        """Make the clip and put it in the slot: True when that started, or why not."""
        job = self._cr_ready()
        if job is None:
            return False
        if not self._cc_there(job):
            return _GONE
        recipe, facts = job["recipe"], dict(job["facts"])
        if not recipe["parts"]:
            return "Add a film, a clip or a picture first."
        gone = next((p["source"] for p in recipe["parts"] if not facts.get(p["source"])), None)
        if gone:
            return "%s is missing. Find it, or take its part out." % os.path.basename(gone)
        job["saving"] = True
        job["run"] += 1                                         # the preview stops: the clip has the processor
        self._cr_show(saving=True, pct=0, error="", play=dict(self.get("cut_room")["play"], busy=False))
        told = [0.0]

        def _progress(part):
            now = time.monotonic()
            if now - told[0] >= 0.2:
                told[0] = now
                self.ctx.loop.post(lambda: self._cr is job and self._cr_show(pct=round(100 * part)))

        def _make():
            path, why = None, ""
            try:
                path = cutting_room.save(recipe, facts, job["slot"], job["fps"], job["project"], job["name"], job["alpha"],
                                         cancelled=lambda: self._cr is not job, progress=_progress)
            except OSError as exc:
                why = "The clip could not be saved in the project folder: %s" % (exc.strerror or exc)
            except Exception as exc:                            # noqa: BLE001
                why = str(exc) or exc.__class__.__name__

            def _done():
                if self._cr is not job:
                    if path:                                    # closed as it finished: nothing uses it
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                    return
                job["saving"] = False
                if not path or not self._cc_there(job):
                    self._cr_show(saving=False, error=why or _GONE)
                    self._cr_have(job, recipe)                  # the preview that was stopped
                    return
                try:
                    cutting_room.save_draft(job["project"], job["rel"], None)
                except OSError:                                 # opens on the same parts either way
                    pass
                self.room_close()
                self._cc_assign(job["rel"], path)
            self.ctx.loop.post(_done)
        threading.Thread(target=_make, daemon=True, name="pad-cutting-room-save").start()
        return True
