"""The Replace Images tab's "Repaint" window (PAD-2666): a picture that is there, changed after a few words.

A part of :class:`webui.picture_maker_ui.PictureMakerMixin`: a repaint is the same one go at a time, with the same
progress, Stop and Close.  The ``mkpic`` state has ``repaint`` set, and the page shows the other window for it.  One
picture gets a few versions to pick from; a set gets one each, all with the same words and seed so they match."""

import os
import random

from . import compat
from .job_dock import dock_of
from .rpc import rpc

TITLE = "Repaint"
#: Pictures in one set.  At 5 minutes each that is a day and a half.
SET_MAX = 400


class RepaintMixin:
    """``_mp_now`` of a repaint: ``repaint`` True, ``many`` whether it is a set, ``rels``, and for a set ``done``
    (``{rel: file}``), ``go`` (what that was made with) and ``turn`` (the slots of the go at work)."""

    @rpc
    def rp_open(self, rel):
        """The window for the one picture *rel*."""
        return self._rp_open([rel], False)

    @rpc
    def rp_open_many(self, rels):
        """The window for the set *rels*, without what cannot be repainted."""
        return self._rp_open(list(dict.fromkeys(rels)), True)

    def _rp_open(self, rels, many):
        from ..core import picture_maker
        now = self._mp_now
        if self._mp_busy_for(None):
            return False
        if self._mp_job:
            self._mp_set(open=True)             # the one at work, whoever asks
            return True
        asked = len(rels)
        rels = [r for r in rels if self._mp_offered(r)]
        if not rels:
            return False
        if many:
            n = self._image_set()
            takes = self._set_state()[2] if n > 1 else None
            rels = [r for r in rels if not self._is_waiting(r) and (takes is None or takes.get(r))]
            if len(rels) > SET_MAX:
                compat.messagebox.showinfo(
                    TITLE, "One set can have up to %d pictures, and this one has %d. Select fewer."
                    % (SET_MAX, len(rels)))
                return False
            if not rels:
                compat.messagebox.showinfo(TITLE, "None of these pictures can be repainted now.")
                return False
        elif self._is_waiting(rels[0]):         # PAD-2280: half a file or none
            compat.messagebox.showinfo(
                TITLE, "Extract has not reached this picture yet. Try again once its row fills in.")
            return False
        elif not self._set_takes(rels[0], self._image_set()):
            return False
        if self._rp_same(now, rels, many):
            st, kept = self.get("mkpic"), {}
            if many and now["done"] and st["undone"]:
                kept = {"source": st["source"]}     # it goes on as it began
            self._mp_set(**dict(self._rp_starts(rels), open=True, **kept), **self._rp_engine())
            return True
        w = h = 0
        if not many:
            try:
                w, h = self._rp_size(rels[0])
            except Exception as e:                      # noqa: BLE001 - said to the user
                compat.messagebox.showinfo(TITLE, "This slot's own picture could not be read: %s" % e)
                return False
        self._mp_clear()
        name = "%d pictures" % len(rels) if many else os.path.basename(rels[0])
        self._mp_now = {"repaint": True, "many": many, "rels": rels, "rel": None if many else rels[0], "name": name,
                        "project": self._scan_dir, "size": (w, h), "orig": None, "pics": [], "done": {}, "go": None,
                        "turn": []}
        why = picture_maker.problem()
        self.set(mkpic={
            "open": True, "repaint": True, "many": many, "state": "error" if why else "ask", "error": why,
            "blocked": bool(why), "name": name, "w": w, "h": h, "text": "", "kind": "style", "box": None,
            "skipped": asked - len(rels), **self._rp_starts(rels), **self._rp_engine(), "said": "", "left": "",
            "pct": 0, "stopping": False, "pics": [], "coming": 0, "forming": None, "set": [], "undone": 0, "went": None})
        self._rp_show_set()
        return True

    def _rp_same(self, now, rels, many):
        return bool(now and now.get("repaint")) and now["many"] == many and now["rels"] == rels \
            and self._norm_dir(now["project"]) == self._norm_dir(self._scan_dir)

    def _rp_size(self, rel):
        from ..core.image import open_picture
        with open_picture(self._pixel_orig_path(rel)) as im:
            return im.size

    def _rp_engine(self):
        from ..core import picture_maker
        return {"card": False, "count": picture_maker.REPAINT.count, "given_up": False,
                "size": self._mp_download(picture_maker.REPAINT)}

    def _rp_mine(self, rel):
        """The replacement of *rel* for the theme picked, or ""."""
        n, picks, _rows = self._set_state()
        path = picks.get(rel) if n > 1 else None
        path = path or self._assignments.get(rel)
        return path if isinstance(path, str) and os.path.isfile(path) else ""

    def _rp_starts(self, rels):
        """The pictures it can start from.  A replacement comes first: it is what the game would show."""
        starts = [{"game": self._pixel_orig_path(r) or "", "mine": self._rp_mine(r)} for r in rels]
        both = any(s["mine"] for s in starts)
        return {"starts": starts, "both": both, "source": "mine" if both else "game"}

    def _rp_show_set(self):
        now = self._mp_now
        if now and now.get("many"):
            self._mp_set(set=[{"name": os.path.basename(r), "path": now["done"].get(r, "")} for r in now["rels"]],
                         went=now["go"] and {k: now["go"][k] for k in ("text", "source")},
                         undone=sum(1 for r in now["rels"] if r not in now["done"]))

    @rpc
    def rp_start(self, text, kind="style", source="game", box=None):
        """Repaint after *text*.  *kind*: "style" or "thing"; *source*: "mine" starts from the replacement where there
        is one; *box*: ``[x, y, w, h]`` around the thing, as shares of the picture.  A set that was stopped goes on
        with the pictures still to do when the words are the same."""
        from ..core import picture_maker as maker
        now, st = self._mp_now, self.get("mkpic") or {}
        text = " ".join(str(text or "").split())
        if self._mp_job or not now or not now.get("repaint") or st.get("blocked"):
            return False
        style = now["many"] or kind != "thing"
        why = maker.refusal(text, repaint=True) if text else \
            "Describe the style first." if style else "Describe the change first."
        if why:
            self._mp_set(state="error", error=why, text=text)
            return False
        box = None if style else self._rp_box(box, now["size"])
        starts = {r: (s["mine"] if source == "mine" else "") or s["game"] for r, s in zip(now["rels"], st["starts"])}
        self._mp_set(kind="style" if style else "thing", source=source,
                     box=[v / now["size"][i % 2] for i, v in enumerate(box)] if box else None)
        if not now["many"]:
            job, seed = maker.Repaint(starts[now["rel"]], now["size"], style, box), random.randrange(1 << 31)
            self._mp_go(now, text, maker.REPAINT.count, lambda files, folder, **kw: maker.repaint(
                text, [job], folder, files, seed, maker.REPAINT.count, **kw), maker.REPAINT)
            return True
        turn = [r for r in now["rels"] if r not in now["done"]]
        go = now["go"]
        if not go or not turn or (go["text"], go["source"]) != (text, source):
            go = now["go"] = {"text": text, "source": source, "seed": random.randrange(1 << 31)}
            now["done"], turn = {}, list(now["rels"])
            self._rp_show_set()
        now["turn"], now["failed"] = turn, 0

        def _paint(files, folder, **kw):
            jobs = []
            for r in turn:
                try:
                    size = self._rp_size(r)
                except Exception:                       # noqa: BLE001 - said when its turn comes
                    size = (1, 1)
                jobs.append(maker.Repaint(starts[r], size, True, None))
            maker.repaint(text, jobs, folder, files, go["seed"], on_fail=_failed, **kw)

        def _failed(n, why):
            now["failed"] += 1
            self._mp_log("Repainting %s: %s" % (os.path.basename(turn[n]), why), "error")
        self._mp_go(now, text, len(turn), _paint, maker.REPAINT)
        return True

    @staticmethod
    def _rp_box(box, size):
        """*box* in pixels of a picture of *size*, or None for one that is none."""
        try:
            x, y, w, h = (min(1.0, max(0.0, float(v))) for v in box)
        except (TypeError, ValueError):
            return None
        x, w = round(x * size[0]), round(w * size[0])
        y, h = round(y * size[1]), round(h * size[1])
        return (x, y, w, h) if w >= 1 and h >= 1 else None

    def _rp_add(self, now, path, n):
        """Picture *n* of the set's go is done."""
        now["done"][now["turn"][n]] = path
        self._mp_set(coming=max(0, self.get("mkpic")["coming"] - 1), forming=None)
        self._rp_show_set()

    def _rp_end(self, job, now, err):
        name, many, stopped = now["name"], now["many"], job["stop"].is_set()
        made = job.get("made", 0)
        lost = now.get("failed", 0) if many else 0
        if lost and not err:
            err = "%d of the pictures could not be repainted. The log says why." % lost
        self._mp_set(state="error" if err else "ask", error=err or "", coming=0, forming=None, stopping=False, pct=0,
                     said="", left="", **self._rp_engine())
        self._rp_show_set()
        dock_of(self).end("mkpic", failed=bool(err), stopped=stopped)
        if err:
            self.log("Repainting %s: %s" % (name, err), "error")
        elif stopped:
            self.log("Stopped repainting %s." % name, "info")
        elif many:
            self.log("Repainted %d pictures. Take them over in the Repaint window." % made, "success")
        else:
            self.log("Repainted %s. Pick a version in the Repaint window." % name, "success")

    @rpc
    def rp_use(self, picks):
        """Make the repainted pictures at *picks* the replacements: of the window's slot (one version), or each of its
        own slot in a set, all as one step to undo."""
        from ..core import picture_maker
        now = self._mp_now
        if not now or not now.get("repaint") or not isinstance(picks, list):
            return False
        if not now["many"]:
            return self.mp_use(picks[0] if picks else None)
        if self._mp_job:
            return False
        rels = [now["rels"][i] for i in picks if isinstance(i, int) and 0 <= i < len(now["rels"])]
        rels = [r for r in rels if r in now["done"]]
        if self._norm_dir(now["project"]) != self._norm_dir(self._scan_dir):
            compat.messagebox.showinfo(TITLE, "The project these pictures were made for is no longer open. Open it "
                                              "again to use them.")
            return False
        n = self._image_set()
        takes = self._set_state()[2] if n > 1 else None
        rels = [r for r in rels if r in self._by_rel and (takes is None or takes.get(r))]
        if not rels:
            return False
        try:
            pairs = {r: picture_maker.keep(now["done"][r], now["project"], "%s %s" % (
                os.path.splitext(os.path.basename(r))[0][:20], now["go"]["text"])) for r in rels}
        except OSError as e:
            compat.messagebox.showerror(TITLE, "The pictures could not be saved: %s" % e)
            return False
        if n > 1:
            from ..plugins.stern import scene_variants as SV
            with self._u_theme_step(n, rels):
                for r, path in pairs.items():
                    SV.set_picture(self._scan_dir, n, r, path)
            self.on_image_set(n)
        else:
            self._orig_use(pairs)
        self.log("Replace Images: %d repainted pictures are now replacements." % len(pairs), "info")
        self._focus(rels, rels[0])
        self._mp_set(open=False)
        return True
