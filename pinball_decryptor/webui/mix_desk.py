"""PAD-2780: the Replace Audio tab's "Mix desk" window.

The user puts parts of several sounds in a row, with cuts or crossfades between them, lays others over them, and the sound
they make is the slot's replacement (``core/mix_desk.py``).  The files themselves are never changed.

The window is the tab's ``mix_desk`` key, open while that is set.  The page changes the parts and sends all of them after
every change (:meth:`mix_change`); ``seq`` counts up when they were changed here, and the page takes them over then.  What
was not used yet is kept in the project, for each slot.
"""

import os
import shutil
import threading
import time

from ..core import mix_desk, pad_temp, staged_originals
from ..core.audio import detect_audio_info
from .tabs.base import rpc

QUIET = 0.15                            # seconds without a change before the mix is made again
COLUMNS = 6000                          # of the waveform of a whole sound: a part shows a stretch of it
_GONE = "That sound is not in the list any more. Close this and pick it again."


def _said(exc):
    return str(exc) or exc.__class__.__name__


class MixDeskMixin:
    _mx = None                          # the open window's job, or None

    def _mx_show(self, **values):
        self.set(mix_desk=dict(self.get("mix_desk") or {}, **values))

    def _mx_run(self, job, name, work):
        """Run *work* on a thread.  What it returns is called on the app's loop, unless the window has closed by then."""
        def _run():
            done = work()
            if done is not None:
                self._after(0, lambda: self._mx is job and done())
        thread = threading.Thread(target=_run, daemon=True, name="pad-mix-desk-" + name)
        job["threads"] = [t for t in job["threads"] if t.is_alive()] + [thread]
        thread.start()

    # ---------------------------------------------------------------- open and close
    @rpc
    def mix_open(self, rel):
        """The window for the sound *rel*: on the work not used yet, or on the parts its replacement was made from, or else
        with its replacement as the first part."""
        if not rel or rel not in self._by_rel:
            return False
        self.mix_close()
        self._cancel_select_job()
        self.stop_all_preview_playback()
        rep, project = self._open_target(rel, "rep"), self._cut_project()
        scratch = pad_temp.mkdtemp(prefix="pad-mixdesk-")
        stock = float(self._by_rel[rel].duration or 0)
        job = self._mx = {"rel": rel, "project": project, "dir": scratch, "sounds": mix_desk.Sounds(scratch), "stock": stock,
                          "facts": {}, "recipe": mix_desk.clean({}, {}.get), "was": None, "seq": 0, "run": 0, "saving": False,
                          "mixes": [], "threads": [], "name": os.path.splitext(os.path.basename(rel))[0]}
        self.set(mix_desk={"rel": rel, "slot": job["name"], "stock": stock, "limit": self._compute_preview_limit(rel, float("inf")),
                           "rate": mix_desk.RATES[0], "seq": 0, "parts": [], "over": [], "pick": 0, "sources": {}, "busy": True,
                           "error": "", "saving": False, "pct": 0, "play": {"path": "", "busy": False, "error": ""}})
        gone = lambda: self._mx is not job                          # noqa: E731

        def _read():
            made = self._mx_here(mix_desk.find(project, rep)) if rep else None
            kept = self._mx_here(mix_desk.draft(project, rel))
            recipe, facts, why = kept or made, {}, ""
            for lane in mix_desk.LANES:
                for part in [*(recipe or {}).get(lane, ()), *(made or {}).get(lane, ())]:
                    self._mx_read(job, part["source"], facts, gone)
            if recipe is None and rep:
                try:
                    facts[rep] = job["sounds"].read(rep, gone)
                    if facts[rep]:
                        recipe = {"parts": [mix_desk.new_part(rep, facts[rep], None, 1)]}
                except Exception as exc:                            # noqa: BLE001 - said, and the window is empty
                    why = _said(exc)
            info = None
            if not stock:                                           # opened before the list has read how long it is
                path = self._stock_path(rel)
                info = detect_audio_info(path) if path else None
            if gone():
                return None
            if made:
                job["was"] = mix_desk.clean(made, facts.get)

            def _done():
                job["facts"].update(facts)
                if info is not None and rel in self._by_rel:
                    self._apply_meta(self._scan_id, rel, info)
                    job["stock"] = float(self._by_rel[rel].duration or 0)
                    self._mx_show(stock=job["stock"], limit=self._compute_preview_limit(rel, float("inf")))
                self._mx_show(busy=False, error=why)
                self._mx_take(job, recipe or {}, 0, keep=bool(kept))
            return _done
        self._mx_run(job, "open", _read)
        return True

    def _mx_here(self, recipe):
        """*recipe* with every sound of the game in it taken as it came off the card: a build writes the user's own over the
        file in the project, and keeps the game's aside."""
        if not recipe:
            return recipe
        root = os.path.abspath(self._scan_dir or self._cut_project() or ".")

        def one(source):
            try:
                inside = os.path.relpath(source, root).replace(os.sep, "/")
            except ValueError:                                      # on another drive
                return source
            inside = inside[len(staged_originals.ORIG_DIR) + 1:] if inside.startswith(staged_originals.ORIG_DIR + "/") else inside
            return self._stock_path(inside) or source if inside in self._by_rel else source
        return {**recipe, **{lane: [dict(p, source=one(p["source"])) for p in recipe[lane]] for lane in mix_desk.LANES}}

    @staticmethod
    def _mx_read(job, source, facts, gone):
        """Put what there is to know of *source* in *facts*; None when it is gone or cannot be read."""
        if source not in facts and not gone():
            try:
                facts[source] = job["sounds"].read(source, gone)
            except Exception:                                       # noqa: BLE001 - the page names the file and asks for it
                facts[source] = None

    @rpc
    def mix_close(self):
        """The window closed: whatever it was doing stops, and the scratch copies go.  Its parts are kept for the next time."""
        job, self._mx = self._mx, None
        if job is None:
            return True
        self.set(mix_desk=None)

        def _run():
            for thread in job["threads"]:
                thread.join()
            shutil.rmtree(job["dir"], ignore_errors=True)
        threading.Thread(target=_run, daemon=True, name="pad-mix-desk-end").start()
        return True

    def _mx_ready(self):
        job, shown = self._mx, self.get("mix_desk") or {}
        return job if job is not None and not shown.get("busy") and not job["saving"] else None

    # ---------------------------------------------------------------- the parts
    def _mx_take(self, job, recipe, pick, keep=True):
        """The parts were changed here: show them, with the part *pick* (an id, or 0) picked."""
        job["seq"] += 1
        self._mx_have(job, recipe, keep, seq=job["seq"], pick=pick)

    def _mx_have(self, job, recipe, keep=True, **more):
        """Take *recipe* over, keep it in the project, and make the mix again."""
        facts = dict(job["facts"])
        recipe = job["recipe"] = mix_desk.clean(recipe, facts.get)
        if keep:
            try:
                same = job["was"] is not None and job["was"] == recipe
                mix_desk.save_draft(job["project"], job["rel"], None if same else recipe)
            except OSError as exc:
                more["error"] = "Your parts could not be kept in the project folder: %s" % (exc.strerror or exc)
        job["run"] += 1
        run, used = job["run"], {p["source"] for lane in mix_desk.LANES for p in recipe[lane]}
        whole = bool(used) and all(facts.get(s) for s in used)
        play = dict((self.get("mix_desk") or {}).get("play") or {}, busy=whole, error="", **({} if used else {"path": ""}))
        self._mx_show(parts=recipe["parts"], over=recipe["over"], rate=mix_desk.mix_rate(recipe, facts.get), play=play,
                      sources={s: {"name": os.path.basename(s), "missing": not facts.get(s),
                                   **({k: facts[s][k] for k in ("seconds", "ver", "wav")} if facts.get(s) else {})}
                               for s in used}, **more)
        if whole:
            self._mx_run(job, "mix", lambda: self._mx_mix(job, run, recipe, facts))

    def _mx_mix(self, job, run, recipe, facts):
        """The mix to hear, made once the hand is still."""
        stale = lambda: self._mx is not job or job["run"] != run    # noqa: E731
        until = time.monotonic() + (QUIET if run > 1 else 0)
        while time.monotonic() < until:
            time.sleep(0.03)
            if stale():
                return None
        path, why = os.path.join(job["dir"], "mix-%d.wav" % run), ""
        try:
            if not mix_desk.make(recipe, facts.get, job["sounds"], path, stale):
                return None
        except Exception as exc:                                    # noqa: BLE001
            path, why = "", _said(exc)

        def _done():
            if stale():
                return
            self._mx_show(play={"path": path, "busy": False, "error": why})
            job["mixes"].append(path)
            for old in job["mixes"][:-2]:                           # the page may still play the last one
                try:
                    os.remove(old)
                    job["mixes"].remove(old)
                except OSError:
                    pass
        return _done

    @rpc
    def mix_change(self, recipe):
        """The page changed the parts: all of them, in their order."""
        job = self._mx_ready()
        if job is None or not isinstance(recipe, dict):
            return False
        # only files picked here
        self._mx_have(job, {lane: [p for p in recipe.get(lane) or () if isinstance(p, dict) and p.get("source") in job["facts"]]
                            for lane in mix_desk.LANES})
        return True

    def _mx_ask(self, title, multiple):
        from .tabs.audio import _AUDIO_FILETYPES
        got = self._ask_path("open_many" if multiple else "open", "audio_replacement", title, filetypes=_AUDIO_FILETYPES)
        return [os.path.normpath(p) for p in ([got] if isinstance(got, str) else got or ()) if p]

    @rpc
    def mix_add(self, lane, after=0, at=0.0):
        """More sounds, picked or dropped: in the row after the part *after* (its id) or at its end, or over it from *at*
        (seconds of the mix) on."""
        job = self._mx_ready()
        if job is None or lane not in mix_desk.LANES or not self._mx_room(job, lane):
            return False
        paths = self._mx_ask("Choose sounds to add", True)
        return bool(paths) and self._mx is job and self._mx_put(job, lane, paths, after, at)

    @rpc
    def mix_original(self, lane, after=0, at=0.0):
        """The sound the slot came with, added like :meth:`mix_add` does."""
        job = self._mx_ready()
        if job is None or lane not in mix_desk.LANES or not self._mx_room(job, lane):
            return False
        path = self._stock_path(job["rel"]) if job["rel"] in self._by_rel else None
        if not path:
            self._mx_show(error="The original sound is not in the project folder.")
            return False
        return self._mx_put(job, lane, [path], after, at, whole=True)

    def _mx_room(self, job, lane):
        room = mix_desk.MOST - len(job["recipe"][lane])
        if room <= 0:
            self._mx_show(error=self._mx_full())
        return max(0, room)

    @staticmethod
    def _mx_full():
        return "There is room for %d sounds here." % mix_desk.MOST

    def _mx_put(self, job, lane, paths, after, at, whole=False):
        room = self._mx_room(job, lane)
        self._mx_show(busy=True, error="")
        gone = lambda: self._mx is not job                          # noqa: E731

        def _read():
            facts, good, wrong = {}, [], []
            for path in paths[:room]:
                try:
                    facts[path] = job["sounds"].read(path, gone)
                    good.append(path)
                except Exception as exc:                            # noqa: BLE001
                    wrong.append("%s: %s" % (os.path.basename(path), _said(exc)))
                if gone():
                    return None
            if len(paths) > room:
                wrong.append("%s The files after that were left out." % self._mx_full())

            def _done():
                job["facts"].update(facts)
                self._mx_show(busy=False, error=" ".join(wrong))
                if good:
                    self._mx_join(job, lane, good, after, at, whole)
            return _done
        self._mx_run(job, "add", _read)
        return True

    def _mx_join(self, job, lane, good, after, at, whole):
        recipe, facts = job["recipe"], job["facts"]
        rate = mix_desk.mix_rate(recipe, facts.get)
        row = mix_desk.total({"parts": recipe["parts"], "over": []}, rate) / rate if recipe["parts"] else 0.0
        ident = max([p["id"] for lane_ in mix_desk.LANES for p in recipe[lane_]] + [0]) + 1
        new = []
        for i, path in enumerate(good):
            if lane == "parts":
                room = None if whole or not job["stock"] else max(0.0, job["stock"] - row) / len(good)
                new.append(mix_desk.new_part(path, facts[path], room, ident + i))
            else:
                new.append(mix_desk.new_over(path, facts[path], max(0.0, float(at or 0)), row, ident + i))
                at = new[-1]["at"] + new[-1]["end"]                 # several stand one behind the other
        now = recipe[lane]
        spot = next((i + 1 for i, p in enumerate(now) if lane == "parts" and p["id"] == after), len(now))
        self._mx_take(job, {**recipe, lane: now[:spot] + new + now[spot:]}, new[0]["id"])

    @rpc
    def mix_find(self, part_id):
        """The file of the part *part_id* is gone: the user shows where it is now, or picks another one for it."""
        job = self._mx_ready()
        part = job and next((p for lane in mix_desk.LANES for p in job["recipe"][lane] if p["id"] == part_id), None)
        if not part:
            return False
        gone_file = part["source"]
        got = self._mx_ask("Find %s" % os.path.basename(gone_file), False)
        if not got or self._mx is not job:
            return False
        path = got[0]
        self._mx_show(busy=True, error="")

        def _read():
            about, why = None, ""
            try:
                about = job["sounds"].read(path, lambda: self._mx is not job)
            except Exception as exc:                                # noqa: BLE001
                why = _said(exc)

            def _done():
                self._mx_show(busy=False, error=why)
                if about:
                    job["facts"][path] = about
                    self._mx_take(job, {lane: [dict(p, source=path) if p["source"] == gone_file else p
                                               for p in job["recipe"][lane]] for lane in mix_desk.LANES}, part_id)
            return _done
        self._mx_run(job, "find", _read)
        return True

    @rpc(loop=False)
    def mix_levels(self, path):
        """The waveform of a sound that is open in the window."""
        from ..core import audio_levels
        job = self._mx
        if job is None or os.path.dirname(os.path.abspath(path)) != os.path.abspath(job["dir"]):
            return None
        return audio_levels.levels(path, COLUMNS)

    # ---------------------------------------------------------------- using it
    @rpc
    def mix_use(self):
        """Save the mix and put it in the slot: True when that started, or why not."""
        job = self._mx_ready()
        if job is None:
            return False
        there = lambda: job["rel"] in self._by_rel and job["project"] == self._cut_project()       # noqa: E731
        if not there():
            return _GONE
        recipe, facts = job["recipe"], dict(job["facts"])
        if not mix_desk.has_parts(recipe):
            return "Add a sound first."
        gone = next((p["source"] for lane in mix_desk.LANES for p in recipe[lane] if not facts.get(p["source"])), None)
        if gone:
            return "%s is missing. Find it, or take its part out." % os.path.basename(gone)
        job["saving"] = True
        job["run"] += 1                                             # a mix being made to hear stops
        self._mx_show(saving=True, pct=0, error="", play=dict(self.get("mix_desk")["play"], busy=False))
        told = [0.0]

        def _progress(part):
            now = time.monotonic()
            if now - told[0] >= 0.2:
                told[0] = now
                self._after(0, lambda: self._mx is job and self._mx_show(pct=round(100 * part)))

        def _make():
            path, why = None, ""
            try:
                path = mix_desk.save(recipe, facts.get, job["sounds"], job["project"], job["name"],
                                     cancelled=lambda: self._mx is not job, progress=_progress)
            except OSError as exc:
                why = "The mix could not be saved in the project folder: %s" % (exc.strerror or exc)
            except Exception as exc:                                # noqa: BLE001
                why = _said(exc)

            def _done():
                if self._mx is not job:
                    if path:                                        # closed as it finished: nothing uses it
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                    return
                job["saving"] = False
                if not path or not there():
                    self._mx_show(saving=False, error=why or _GONE)
                    self._mx_have(job, recipe)                      # the mix that was stopped
                    return
                try:
                    mix_desk.save_draft(job["project"], job["rel"], None)
                except OSError:                                     # opens on the same parts either way
                    pass
                self.mix_close()
                self._assign_file(job["rel"], path)
            self._after(0, _done)
        thread = threading.Thread(target=_make, daemon=True, name="pad-mix-desk-save")
        job["threads"].append(thread)
        thread.start()
        return True
