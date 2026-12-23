"""PAD-2290: "Sharpen with AI" on the Video and Images tabs.

A replacement smaller than its slot has to be made bigger, and scaled up
plainly it looks soft.  Ticked, core/sharpen.py's upscaler redraws it first.
This mixin keeps the ticks, asks before the tool's one download, makes the
ticked files ahead of the build (what it makes, the build finds: the same
:class:`core.sharpen.Job`) and shows the result in the Replacement pane.

The tab gives it:
  ``_sh_word``           "clip" / "picture"
  ``_sh_save()``         keep the ticks with the project
  ``_sh_refresh(rel)``   draw the Replacement pane of *rel* again
  ``_sh_current()``      the row in the preview
  ``_sh_pick(rel)``      the file that goes into it, or None
  ``_sh_how(rel)``       what else its Job depends on (hashable)
  ``_sh_make_job(rel, pick)``  ``(Job or None, its size, the slot's size)``;
                         called on a worker
  ``_sh_blocked(rel)``   why it can't be sharpened as the tab is set, or ""
  ``_sh_ticked(rels)``   put right what a tick excludes

Store key: ``sharp`` {rel, on, phase, pct, text, tip, flip, plain}, or None
where there is nothing to offer.
"""

import logging
import os
import threading
import time

from . import compat
from .rpc import rpc

log = logging.getLogger(__name__)

TITLE = "Sharpen with AI"
#: how often the bar moves
_TICK = 0.25


class SharpenMixin:
    _sh_word = "clip"

    def _sh_init(self):
        self._sharp = set()
        self._sh_known = {}         # rel -> (token, Job or None, size, slot size)
        self._sh_probing = set()
        self._sh_failed = {}        # Job key -> why
        self._sh_refused = ""       # why the tool can't be used here
        self._sh_plain = False      # the player shows the file as picked
        self._sh_doing = None       # (rel or None while the tool is set up, 0..1)
        self._sh_lock = threading.Lock()
        self._sh_worker = None
        self._sh_kicked = False
        self.set(sharp=None)

    def _sh_offered(self):
        from ..core import sharpen
        try:
            return bool(self.mfr is not None and self._scan_dir
                        and sharpen.offered(self.mfr))
        except Exception:                               # noqa: BLE001
            return False

    # -- one row -----------------------------------------------------------
    def _sh_token(self, rel, pick):
        try:
            st = os.stat(pick)
            return (self._scan_dir, pick, st.st_size, st.st_mtime_ns,
                    self._sh_how(rel))
        except OSError:
            return None

    def _sh_entry(self, rel, look=False):
        """``(token, Job or None, size, slot size)`` of *rel*'s pick, or None
        while it is not known (*look*: find out now, on a worker)."""
        pick = self._sh_pick(rel)
        token = self._sh_token(rel, pick) if pick else None
        if token is None:
            return None
        have = self._sh_known.get(rel)
        if have is not None and have[0] == token:
            return have
        if not look:
            return None
        try:
            job, mine, slot = self._sh_make_job(rel, pick)
        except Exception:                               # noqa: BLE001
            log.exception("sharpen: %s", rel)
            job, mine, slot = None, None, None
        self._sh_known[rel] = have = (token, job, mine, slot)
        return have

    def _sh_shown(self, rel, path):
        """What the Replacement pane shows for *rel*, picked as *path*."""
        if self._sh_plain or not path or rel not in self._sharp:
            return path
        have = self._sh_entry(rel)
        if (have is None or have[1] is None or self._sh_blocked(rel)
                or not have[1].done()):
            return path
        return have[1].path

    def _sh_publish(self):
        """The row under the preview, for the row it shows."""
        rel = self._sh_current()
        if not rel or not self._sh_offered() or not self._sh_pick(rel):
            self.set(sharp=None)
            return
        have = self._sh_entry(rel)
        if have is None:
            self._sh_probe(rel)
            if (self.get("sharp") or {}).get("rel") != rel:
                self.set(sharp=None)
            return
        _token, job, mine, slot = have
        on = rel in self._sharp
        if job is None:                 # as big as its slot
            self.set(sharp=None)
            return
        self.set(sharp=dict(self._sh_words(rel, on, job, mine, slot),
                            rel=rel, on=on, plain=self._sh_plain))

    def _sh_words(self, rel, on, job, mine, slot):
        word = self._sh_word
        out = {"phase": "", "pct": 0, "flip": False}
        why = self._sh_blocked(rel)
        if why:
            return dict(out, text=why)
        if not on:
            return dict(out, text="Your %s is %d×%d and its slot is %d×%d, so "
                        "it will be made bigger and may look soft."
                        % ((word,) + tuple(mine) + tuple(slot)))
        if job.done():
            return dict(out, phase="done", flip=True, text=(
                "The Replacement pane shows your %s as you picked it." % word
                if self._sh_plain else
                "The Replacement pane shows the sharpened %s." % word))
        failed = self._sh_failed.get(job.key) or self._sh_refused
        if failed:
            return dict(out, phase="failed", text="Not sharpened: %s. The %s "
                        "is made bigger the plain way." % (failed, word))
        doing = self._sh_doing
        if doing is not None and doing[0] is None:
            from ..core import sharpen
            return dict(out, phase="setup", pct=round(100 * doing[1]),
                        text="Downloading the sharpening tool (%d MB, once)…"
                        % (sharpen.download_size() // 1_000_000))
        if doing is not None and doing[0] == rel:
            return dict(out, phase="work", pct=round(100 * doing[1]),
                        text="Sharpening this %s…" % word)
        if self._sh_worker is None:
            return dict(out, phase="wait", text="This %s is sharpened when "
                        "you build." % word)
        return dict(out, phase="wait", text="Waiting for its turn…")

    def _sh_probe(self, rel):
        if rel in self._sh_probing:
            return
        self._sh_probing.add(rel)

        def work():
            self._sh_entry(rel, look=True)
            self.ctx.loop.post(landed)

        def landed():
            self._sh_probing.discard(rel)
            if rel != self._sh_current():
                return
            have = self._sh_entry(rel)
            if have is not None:
                if (have[1] is not None and rel in self._sharp
                        and have[1].done()):
                    self._sh_refresh(rel)       # its pane can show it now
                self._sh_publish()
        threading.Thread(target=work, name="sharpen-look",
                         daemon=True).start()

    # -- the ticks ---------------------------------------------------------
    @rpc
    def set_sharpen(self, rels, on):
        """Tick or untick "Sharpen with AI" for *rels* (one row, or the
        selection: only what is smaller than its slot is ticked)."""
        rels = [r for r in dict.fromkeys(rels or ())
                if r in self._by_rel and self._sh_pick(r)]
        if not rels or not self._sh_offered():
            return False
        if not on:
            return self._sh_put([r for r in rels if r in self._sharp], False)
        from ..core import sharpen
        if not sharpen.installed() and not compat.messagebox.askyesno(
                TITLE,
                "PAD needs a sharpening tool for this (Real-ESRGAN, free and "
                "open source). It downloads once, about %d MB.\n\n"
                "It runs on this computer's graphics card. Your files are "
                "not sent anywhere.\n\nDownload it now?"
                % (sharpen.download_size() // 1_000_000)):
            self._sh_publish()
            return False
        if len(rels) == 1:
            return self._sh_put(rels, True)
        here = self._scan_dir

        def work():
            small = []
            for r in rels:
                have = self._sh_entry(r, look=True)
                if have is not None and have[1] is not None:
                    small.append(r)
            self.ctx.loop.post(landed, small)

        def landed(small):
            if self._scan_dir != here:
                return
            self.log("%s: %d of the %d selected %ss %s smaller than %s slot."
                     % (TITLE, len(small), len(rels), self._sh_word,
                        "is" if len(small) == 1 else "are",
                        "its" if len(small) == 1 else "their"), "info")
            if small:
                self._sh_put(small, True)
        threading.Thread(target=work, name="sharpen-look",
                         daemon=True).start()
        return True

    def _sh_put(self, rels, on):
        if not rels:
            return False
        if on:
            self._sharp |= set(rels)
            self._sh_failed.clear()             # a new tick tries again
            self._sh_refused = ""
            self._sh_ticked(rels)
        else:
            self._sharp -= set(rels)
        self.log("%s: %s for %s." % (
            TITLE, "on" if on else "off",
            rels[0] if len(rels) == 1
            else "%d %ss" % (len(rels), self._sh_word)), "info")
        self._sh_save()
        if self._sh_current() in rels:
            self._sh_refresh(self._sh_current())
        self._sh_kick(fetch=True)
        self._sh_publish()
        return True

    def _sh_menu(self, rels):
        """The row menu's line for *rels*: ``{label, on}`` (*on*: what it
        does), or None."""
        rels = [r for r in rels if self._sh_pick(r)]
        if not rels or not self._sh_offered():
            return None
        if len(rels) == 1:
            have = self._sh_entry(rels[0])
            if have is not None and have[1] is None:
                return None                     # as big as its slot
            on = rels[0] not in self._sharp
            return {"label": TITLE if on else "Stop sharpening with AI",
                    "on": on}
        on = any(r not in self._sharp for r in rels)
        return {"on": on, "label": (
            "Sharpen the small ones with AI" if on
            else "Stop sharpening these with AI")}

    @rpc
    def sharpen_view(self, plain):
        """The Replacement pane: the file as picked, or sharpened."""
        self._sh_plain = bool(plain)
        rel = self._sh_current()
        if rel:
            self._sh_refresh(rel)
        self._sh_publish()
        return True

    # -- making them ahead of the build ------------------------------------
    def _sh_kick(self, fetch=False):
        """Something changed: make what is ticked and not made yet.  Without
        *fetch* only where the tool is here (a project ticked on another
        computer downloads nothing by being opened)."""
        from ..core import sharpen
        if not self._sharp or not self._sh_offered():
            return
        if not (fetch or sharpen.ready()):
            return
        with self._sh_lock:
            self._sh_kicked = True
            if self._sh_worker is None:
                self._sh_worker = threading.Thread(
                    target=self._sh_work, name="sharpen", daemon=True)
                self._sh_worker.start()

    def _sh_next(self):
        first = self._sh_current()
        ticked = sorted(set(self._sharp))
        for rel in ([first] if first in ticked else []) + ticked:
            have = self._sh_entry(rel, look=True)
            if (have is not None and have[1] is not None
                    and not self._sh_blocked(rel) and not have[1].done()
                    and have[1].key not in self._sh_failed):
                return rel, have[1]
        return None

    def _sh_step(self, rel, part):
        now = time.monotonic()
        was = self._sh_doing
        self._sh_doing = (rel, part)
        if was is None or was[0] != rel or now - self._sh_said >= _TICK:
            self._sh_said = now
            self.ctx.loop.post(self._sh_publish)

    def _sh_work(self):
        self._sh_said = 0.0
        while True:
            with self._sh_lock:
                self._sh_kicked = False
            try:
                self._sh_all()
            except Exception:                           # noqa: BLE001
                log.exception("sharpen")
            self._sh_doing = None
            with self._sh_lock:
                if self._sh_kicked:
                    continue
                self._sh_worker = None
            self.ctx.loop.post(self._sh_publish)
            return

    def _sh_all(self):
        from ..core import sharpen
        while True:
            todo = None if self._sh_refused else self._sh_next()
            if todo is None:
                return
            rel, job = todo
            if self._is_running():              # a build makes its own
                time.sleep(0.5)
                continue
            here = self._scan_dir

            def cancel():
                return rel not in self._sharp or self._scan_dir != here
            if not sharpen.ready():
                self._sh_step(None, 0.0)
                ok, why = sharpen.prepare(
                    progress=lambda done, total: self._sh_step(
                        None, done / float(total or 1)),
                    cancel=lambda: not self._sharp)
                if not ok:
                    if why != "cancelled":
                        self._sh_refused = why
                        self.ctx.loop.post(self.log, "%s can't be used: %s."
                                           % (TITLE, why), "warning")
                    continue
                # the build's own early converter left these for the tool
                listed = getattr(self.window, "picks_listed", None)
                if listed is not None:
                    self.ctx.loop.post(listed)
            self._sh_step(rel, 0.0)
            try:
                job.run(cancel=cancel,
                        progress=lambda f, rel=rel: self._sh_step(rel, f))
            except sharpen.Cancelled:
                continue
            except sharpen.Failed as e:
                self._sh_failed[job.key] = str(e)
                self.ctx.loop.post(
                    self.log, "%s: %s was not sharpened: %s."
                    % (TITLE, rel, e), "warning")
            self.ctx.loop.post(self._sh_made, rel)

    def _sh_made(self, rel):
        if rel == self._sh_current():
            self._sh_refresh(rel)
            self._sh_publish()

    def _sh_write(self, data, key, picks, themes):
        """The ticks into the sidecar *data*: those of slots that still have
        a pick (*picks*), or one of a theme's own (*themes(n)*)."""
        if any(r not in picks for r in self._sharp):
            from ..plugins.stern import scene_variants as SV
            own = set(picks)
            for n in range(2, len(SV.set_names(self._scan_dir)) + 1):
                own |= set(themes(n))
            self._sharp &= own
        if self._sharp:
            data[key] = sorted(self._sharp)
        else:
            data.pop(key, None)
