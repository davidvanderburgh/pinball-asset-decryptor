"""PAD-2781: the Images tab's "Use a clip" window for the animations of a dot-matrix display.

The user picks a clip, a stretch of it and a piece of its picture; :mod:`core.dot_clip` makes the animation's pictures
from them, the page plays those in dots, and Use makes them the replacements of the animation's frames in one step.
The clip itself is never changed.

The window is the tab's ``dot_clip`` key, open while that is set.  What the user set lives in the page, which sends all
of it (``opts``) with every question: ``start``, ``end`` (seconds), ``box`` (None: the whole picture), ``first``,
``last`` (pictures of the animation, from 1), ``pace`` (pictures a second), ``how`` (core's KEEP / FIT), ``dither``,
``stretch``.
"""

import base64
import contextlib
import hashlib
import logging
import os
import re
import shutil
import threading

from ..core import clip_cut, dot_clip
from . import video_helpers as vh
from .rpc import rpc

log = logging.getLogger(__name__)

#: a run of pictures longer than this is most likely several animations in a row: the window starts at the picked one
MANY = 300
#: a clip up to this many seconds, or this many times the animation, starts with all of it kept
SHORT, TIMES = 10.0, 4


class DotClipMixin:
    _dc = None                          # the open window's things, or None

    def _dc_show(self, **values):
        got = dict(self.get("dot_clip") or {})
        got.update(values)
        self.set(dot_clip=got)

    def _dc_offered(self, rel):
        """Whether the animation picture *rel* is in can become a clip's.  With theme 2 or later picked, a pick is a
        theme's."""
        return dot_clip.offered(self.mfr) and self._image_set() <= 1

    def _dc_ask(self, name):
        path = self._pick(self.window.ask_open, "video_replacement", "Choose a clip for %s" % name, vh.PICK_FILETYPES)
        return os.path.normpath(path) if path else ""

    # -- the window ---------------------------------------------------------
    @rpc
    def dotclip_open(self, rel, path=""):
        """The window for the animation the picture *rel* is in, on the clip *path* or one the user picks: True when it
        opened."""
        from ..core.image import open_picture
        fr = self._frame_of(rel)
        if fr is None or self._is_running() or not self._dc_offered(rel):
            return False
        rels = [r for r in fr.rels if r in self._by_rel]
        if not rels:
            return False
        self.dotclip_close()
        path = os.path.normpath(path) if path else self._dc_ask(fr.name)
        if not path or rel not in self._by_rel:
            return False
        with open_picture(self._by_rel[rels[0]].abs_path) as im:
            size = im.size
        pace, known = self.mfr.dot_pace(self._scan_dir, fr.name)
        first, last = 1, len(rels)
        if last > MANY and rel in rels:
            first = rels.index(rel) + 1
            last = min(last, first + int(round(3 * pace)) - 1)
        self._dc = {"name": fr.name, "rel": rel, "rels": rels, "project": self._scan_dir, "size": size, "n": 0,
                    "ask": 0, "source": "", "greys": None, "made": None, "saving": False,
                    "shades": self.mfr.dot_shades_of(self._scan_dir, fr.name)}
        self.set(dot_clip={"rel": rel, "name": fr.name, "sw": size[0], "sh": size[1], "count": len(rels),
                           "shades": self._dc["shades"], "first": first, "last": last, "many": len(rels) > MANY,
                           "pace": round(pace, 2), "known": bool(known), "busy": False, "error": "", "file": "",
                           "clip": None, "saving": False, "made": None, "working": False})
        self._dc_read(path)
        return True

    @rpc
    def dotclip_pick(self):
        """Another clip, picked from inside the window."""
        job, shown = self._dc, self.get("dot_clip") or {}
        if job is None or shown.get("busy") or job["saving"]:
            return False
        path = self._dc_ask(job["name"])
        if not path or self._dc is not job:
            return False
        self._dc_read(path)
        return True

    @rpc
    def dotclip_close(self):
        job, self._dc = self._dc, None
        if job is not None:
            job["ask"] += 1                     # stops what is being worked out
            self.mfr.dot_done()
        if self.get("dot_clip"):
            self.set(dot_clip=None)

    def _dc_read(self, path):
        """Read what the clip *path* is on a thread, and show it with the handles and the box where they start."""
        job, shown = self._dc, self.get("dot_clip")
        job["n"] += 1
        job["ask"] += 1
        job["greys"], job["made"] = None, None
        n, size = job["n"], job["size"]
        stock = (shown["last"] - shown["first"] + 1) / shown["pace"]
        self._dc_show(busy=True, error="", file=os.path.basename(path), clip=None, made=None, working=False)

        def _run():
            out = {"error": "", "clip": None}
            try:
                got = dot_clip.read(path)
                total = got["seconds"]
                st = os.stat(path)
                out["clip"] = {"id": n, "path": path, "ver": "%d-%d" % (st.st_size, st.st_mtime_ns), **got,
                               "facts": vh.media_facts(path)[1], "start": 0.0,
                               "end": total if total <= max(SHORT, TIMES * stock) else min(total, stock),
                               "box": list(clip_cut.largest_box((got["w"], got["h"]), size)), "whole": False,
                               "proxy": None, "proxy_err": "", "proxy_busy": False}
            except Exception as exc:                            # noqa: BLE001
                out["error"] = str(exc) or exc.__class__.__name__

            def _done():
                if self._dc is job and job["n"] == n:
                    job["source"] = path if out["clip"] else ""
                    self._dc_show(busy=False, **out)
            self.ctx.loop.post(_done)
        threading.Thread(target=_run, daemon=True, name="pad-dot-clip-read").start()

    @rpc
    def dotclip_proxy(self, clip_id, fmt="mp4"):
        """The page cannot play the clip as it is: make it a copy to look at."""
        clip = (self.get("dot_clip") or {}).get("clip")
        if not clip or clip["id"] != clip_id or clip["proxy"] or clip["proxy_busy"]:
            return False

        def _put(fields):
            now = (self.get("dot_clip") or {}).get("clip")
            if now and now["path"] == clip["path"]:
                self._dc_show(clip={**now, **fields})

        def _work():
            try:
                out, err = vh.browser_proxy(clip["path"], fmt), ""
            except Exception as exc:                            # noqa: BLE001
                out, err = None, str(exc) or exc.__class__.__name__
            self.ctx.loop.post(_put, {"proxy": out, "proxy_err": err, "proxy_busy": False})
        _put({"proxy_busy": True, "proxy_err": ""})
        threading.Thread(target=_work, daemon=True, name="pad-dot-clip-proxy").start()
        return True

    # -- the pictures -------------------------------------------------------
    def _dc_others(self, rels):
        """``{rel: file}`` of the replacements the other pictures have: they take room on the card as well."""
        mine = set(rels)
        return {r: p for r, p in self._assignments.items() if p and r not in mine and r in self._by_rel}

    def _dc_make(self, opts, then):
        """Work out the pictures *opts* asks for on a thread; *then(made, error)* on the loop, unless something else was
        asked for by then."""
        job = self._dc
        job["ask"] += 1
        ask = job["ask"]
        source, size, mfr, folder = job["source"], job["size"], self.mfr, job["project"]
        rels = job["rels"][opts["first"] - 1:opts["last"]]
        others = self._dc_others(rels)
        box = None if opts["box"] is None else tuple(float(v) for v in opts["box"])
        key = (source, round(opts["start"], 4), round(opts["end"], 4), box, len(rels), opts["pace"], opts["how"])

        def stopped():
            return job["ask"] != ask

        def _run():
            made, error = None, ""
            try:
                if job["greys"] and job["greys"][0] == key:
                    grey = job["greys"][1]
                else:
                    grey = dot_clip.greys(source, opts["start"], opts["end"], box, size, len(rels), opts["pace"],
                                          opts["how"], cancelled=stopped)
                if grey is not None and not stopped():
                    job["greys"] = (key, grey)
                    got = dot_clip.fitted(dot_clip.stretched(grey) if opts["stretch"] else grey,
                                          lambda pics: mfr.dot_room(folder, rels, pics, others),
                                          job["shades"], opts["dither"], stopped)
                    if got is not None:
                        pics, (levels, dithered, smooth), room = got
                        made = {"n": ask, "opts": opts, "rels": rels, "pics": pics,
                                "say": {"n": ask, "count": len(rels), "pace": opts["pace"], "first": opts["first"],
                                        "levels": levels, "dithered": dithered, "smooth": smooth, "room": room}}
            except Exception as exc:                            # noqa: BLE001
                if not isinstance(exc, dot_clip.CutError):
                    log.exception("a clip as dots")
                error = str(exc) or exc.__class__.__name__

            def _done():
                if self._dc is job and not stopped():
                    job["made"] = made
                    then(made, error)
                elif self._dc is None:
                    mfr.dot_done()              # closed meanwhile: what was read after that goes as well
            self.ctx.loop.post(_done)
        threading.Thread(target=_run, daemon=True, name="pad-dot-clip").start()

    def _dc_opts(self, opts):
        """The page's *opts*, each in its range."""
        job = self._dc
        count = len(job["rels"])
        first = max(1, min(count, int(opts.get("first") or 1)))
        box = opts.get("box")
        return {"start": max(0.0, float(opts["start"])), "end": float(opts["end"]),
                "box": [float(v) for v in box] if box else None, "first": first,
                "last": max(first, min(count, int(opts.get("last") or count))),
                "pace": max(1.0, min(60.0, float(opts.get("pace") or 20))),
                "how": dot_clip.FIT if opts.get("how") == dot_clip.FIT else dot_clip.KEEP,
                "dither": bool(opts.get("dither", True)), "stretch": bool(opts.get("stretch"))}

    @rpc
    def dotclip_preview(self, opts):
        """Work out the animation as *opts* has it; ``made`` says when it is there (:meth:`dotclip_frames`)."""
        job = self._dc
        if not job or not job["source"] or job["saving"]:
            return False
        self._dc_show(working=True, error="")
        self._dc_make(self._dc_opts(opts), lambda made, error: self._dc_show(
            working=False, error=error, made=made["say"] if made else None))
        return True

    @rpc
    def dotclip_frames(self, n):
        """The pictures of preview *n*, base64: two dots a byte, the left one low."""
        made = self._dc and self._dc["made"]
        return base64.b64encode(dot_clip.packed(made["pics"])).decode("ascii") if made and made["n"] == n else None

    @rpc
    def dotclip_stock(self, first, last):
        """The game's own pictures *first* to *last*, as :meth:`dotclip_frames`."""
        import numpy as np

        from ..core.image import open_picture
        job = self._dc
        if not job:
            return None
        (w, h), pics = job["size"], []
        for rel in job["rels"][max(1, int(first)) - 1:int(last)]:
            one = np.zeros((h, w), np.uint8)
            with contextlib.suppress(Exception), open_picture(self._orig_pane_path(rel)[0]
                                                              or self._by_rel[rel].abs_path) as im:
                a = np.asarray(im.convert("LA"), np.int32)
                if a.shape[:2] == (h, w):
                    one = np.where(a[..., 1] < 128, 0,
                                   np.rint(a[..., 0] * (job["shades"] - 1) / 255)).astype(np.uint8)
            pics.append(one)
        return base64.b64encode(dot_clip.packed(np.stack(pics))).decode("ascii") if pics else None

    @rpc
    def dotclip_use(self, opts):
        """Make the pictures *opts* asks for the animation's replacements: True when that is done or has started, or why
        not."""
        job = self._dc
        if not job or not job["source"]:
            return "That clip is not open any more. Close this and pick it again."
        if self._is_running():
            return "Wait until the job that is running is done."
        if not vh.same_dir(job["project"], self._scan_dir) or any(r not in self._by_rel for r in job["rels"]):
            return "The project has changed since this was opened. Close this and open it again."
        if job["saving"]:
            return True
        opts = self._dc_opts(opts)
        job["saving"] = True
        self._dc_show(saving=True, error="")
        if job["made"] and job["made"]["opts"] == opts:
            self._dc_keep(job["made"], "")
        else:
            self._dc_make(opts, self._dc_keep)
        return True

    def _dc_keep(self, made, error):
        """Save the pictures *made* and give them to their frames, in one step."""
        job = self._dc
        job["saving"] = False
        if made is None:
            self._dc_show(saving=False, working=False, error=error or "PAD could not make these pictures.")
            return
        rels, pics, opts = made["rels"], made["pics"], made["opts"]
        # a folder of its own for each clip: Undo goes back to the files of the one before
        safe = "%s-%s" % (re.sub(r"[^A-Za-z0-9_.-]+", "_", job["name"]).strip(".") or "animation",
                          hashlib.md5("|".join(rels).encode("utf-8") + dot_clip.packed(pics)).hexdigest()[:10])
        folder = os.path.join(job["project"], ".animation_picks", safe)
        try:
            files = dot_clip.save_pngs(pics, folder, job["shades"])
        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            self._dc_show(saving=False, working=False, error="The pictures could not be saved: %s" % exc)
            return
        for r, path in zip(rels, files):
            self._assignments[r] = path
            self._keep_size.discard(r)
            self._place_own.discard(r)
        self._save_staged_changes()
        say, room = made["say"], made["say"]["room"]
        self.log("Replace Images: %s: %d picture(s) made from %s (%.1f s to %.1f s, %g pictures a second%s)."
                 % (job["name"], len(rels), job["source"], opts["start"], opts["end"], opts["pace"],
                    ", the whole part fitted in" if opts["how"] == dot_clip.FIT else ""), "info")
        if room:
            self.log("Replace Images: %s: %d of %d picture(s) fit the game as they are, in %d shades%s."
                     % (job["name"], room["exact"], len(rels), say["levels"],
                        "; %d go to the game's free space (%d KB of it left)" % (room["away"], room["left"] // 1024)
                        if room["away"] else ""), "info" if room["exact"] >= len(rels) else "warning")
        rel = job["rel"] if job["rel"] in rels else rels[0]
        self.dotclip_close()
        self._refresh_image_list()
        if self._current_rel in rels:
            self._render_preview(self._current_rel)
        self._focus(rels, rel)
