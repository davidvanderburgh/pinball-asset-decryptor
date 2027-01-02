"""Video modes: a game from a sentence (PAD-2783). Two goes, each on its own thread: the sentence becomes a plan
(:mod:`..core.video_mode.from_words`), shown with what was left out; then, when the person says so, its pictures and
sounds are made (:mod:`..core.video_mode.word_art`) in a folder of its own, and the finished mode goes into the project.

Stopping the second go keeps what is made by then: the rest stays drawn shapes. Nothing is in the project before the
end, so closing PAD half way leaves nothing behind."""
import copy
import os
import random
import shutil
import threading
import time

from ..core import cutout, mode_writer, picture_maker, sound_maker
from ..core.video_mode import from_words as FW
from ..core.video_mode import word_art as WA
from .cutout import claim_cutter, free_cutter
from .job_dock import dock_of
from .rpc import rpc

EXAMPLE = "A speedboat chases smugglers through a stormy harbor for 40 seconds, dodging mines"
KIND_WORDS = {"chase": "A chase", "aim": "Aim and fire", "boss": "A boss fight", "mash": "Button mash", "tug": "Tug of war",
              "rhythm": "A rhythm game", "dodge": "Dodge the attack"}
SOUND_WORDS = {"fire": "Firing", "hit": "Hit", "music": "Music"}
#: About how long one picture takes, seconds, on the graphics card and on the processor.
A_PICTURE = {True: 15, False: 300}
_ASK = {"open": False, "state": "ask", "text": "", "said": "", "left": "", "pct": 0, "lines": "", "error": "", "blocked": "",
        "example": EXAMPLE, "size": "", "plan": None, "pics": [], "stopping": False, "ready": False}


def _gb(n):
    return "%.1f GB" % (n / 1e9) if n >= 1e8 else ""


def _about(seconds):
    if seconds is None:
        return ""
    return "about %d seconds" % max(5, int(round(seconds / 5.0)) * 5) if seconds < 90 \
        else "about %d minutes" % int(round(seconds / 60.0))


class VmodeWordsMixin:
    """State: the ``words`` key. ``state`` is ask, write (the plan is being written), plan, make, or done. ``go``: the
    mode to open in the editor now."""

    _vw_job = None              # {"stop": Event, ...} while something is at work
    _vw_plan = None             # the Plan shown
    _vw_ready = None            # (plan, staged folder) made and not in a project yet

    def _vw_set(self, **kw):
        self.set(words=dict(self.get("words") or _ASK, **kw))

    # ---- the sentence -> the plan
    @rpc
    def vw_open(self, show=False):
        """What the box needs: why this PC cannot do it, and what there is to download first. *show*: the window too."""
        if self._vw_job or (self.get("words") or {}).get("state") == "plan":
            self._vw_set(open=bool(show) or (self.get("words") or {}).get("open", False))
            return True
        self.set(words=dict(_ASK, open=bool(show), blocked=mode_writer.problem(), size=_gb(mode_writer.download_size()),
                            text=(self.get("words") or {}).get("text", "")))
        return True

    @rpc
    def vw_close(self):
        """The window is closed. What is at work goes on, and its chip opens the window again."""
        now = self.get("words") or {}
        if self._vw_job or self._vw_ready:
            self._vw_set(open=False)
        else:
            self._vw_plan = None
            self.set(words=dict(_ASK, text=now.get("text", "")))
        return True

    @rpc
    def vw_back(self):
        """From the plan to the sentence again."""
        if self._vw_job:
            return False
        self._vw_plan = None
        self._vw_set(state="ask", plan=None, error="")
        return True

    @rpc
    def vw_write(self, text):
        """Write the plan for the sentence *text*."""
        text = " ".join(str(text or "").split())
        if self._vw_job or not text or mode_writer.problem():
            return False
        self._vw_forget()
        job = self._vw_job = {"stop": threading.Event(), "go": "write"}
        self.set(words=dict(_ASK, open=True, state="write", text=text, said="Getting ready…"))

        def post(**kw):
            self.ctx.loop.post(lambda: self._vw_job is job and self._vw_moved(**kw))

        def fetched(done, total):
            pct = int(100 * done / max(1, total))
            if job.get("pct") != pct:
                job["pct"] = pct
                post(said="Downloading the writer: %.1f of %.1f GB" % (done / 1e9, total / 1e9), pct=pct)

        def work():
            plan, why = None, ""
            try:
                mode_writer.ensure(fetched, job["stop"].is_set)
                post(said="Reading your sentence…", pct=0)
                plan = FW.write(text, lambda lines: post(lines=lines), job["stop"].is_set)
            except mode_writer.Cancelled:
                pass
            except Exception as e:                              # noqa: BLE001 - said in the window
                why = str(e) or type(e).__name__
            self.ctx.loop.post(lambda: self._vw_written(job, plan, why))
        self._vw_start(job, work)
        return True

    def _vw_start(self, job, work):
        self._vw_moved()
        job["thread"] = threading.Thread(target=work, daemon=True, name="pad-video-mode-words")
        job["thread"].start()

    def _vw_moved(self, **kw):
        """How far it is, in the window and on its chip."""
        self._vw_set(**kw)
        now = self.get("words")
        dock_of(self).run("vmwords", "Video mode", "play", name=(now["plan"] or {}).get("name", ""), pct=now["pct"],
                          text=now["said"], reopen=self._vw_reopen)

    def _vw_reopen(self):
        """The chip was clicked."""
        now = self.get("words") or {}
        if not dock_of(self).show(self.ns):
            return "Open the Video modes tab of the project this mode was made for."
        if now.get("state") == "done":
            return self._vw_edit(now.get("slug", ""))
        self._vw_set(open=True)
        return ""

    def _vw_written(self, job, plan, why):
        if self._vw_job is not job:
            return
        self._vw_job = None
        stopped = job["stop"].is_set()
        dock_of(self).end("vmwords", failed=bool(why), stopped=stopped)
        if plan is None or stopped:
            self._vw_set(state="ask", said="", lines="", pct=0, error=why)
            return
        self._vw_plan = plan
        pw, sw = picture_maker.problem(), sound_maker.problem()
        ps = 0 if pw else picture_maker.download_size()
        ss = 0 if sw else sum(sound_maker.download_size(k) for k in sound_maker.KINDS)
        sounds = FW.sounds_of(plan)
        self._vw_set(state="plan", said="", lines="", pct=0, error="", plan={
            "kind": KIND_WORDS[plan["kind"]], "name": plan["name"], "goal": plan.goal, "facts": FW.facts(plan),
            "roles": self._vw_roles(plan), "style": plan.get("style", ""),
            "sounds": [{"key": k, "label": SOUND_WORDS[k], "text": t[0]} for k, t in sounds.items()],
            "left": plan["left"], "lost": plan["lost"], "told": plan["told"], "notes": plan["notes"],
            "pictures": {"blocked": pw, "size": _gb(ps), "each": A_PICTURE[picture_maker.engine() is picture_maker.CARD]},
            "sound": {"blocked": sw, "size": _gb(ss), "on": not sw and ss < 1e8,
                      "wait": int(sum(sound_maker.estimate(t[1], 1) for t in sounds.values())) if not sw else 0}})
        self.log("A video mode from: %s" % plan["sentence"], "info")

    @staticmethod
    def _vw_roles(plan):
        out = []
        for r in ("PLACE",) + FW.TAKES[plan["kind"]]:
            if r in plan["roles"] or r in plan["missing"] or r == "PLACE":
                out.append({"key": r, "label": FW.LABELS[r], "text": plan["roles"].get(r, ""),
                            "own": r in plan["made_up"], "needed": r in FW.NEEDS[plan["kind"]] or r in plan["missing"]})
        return out

    # ---- the plan -> the mode
    @rpc
    def vw_make(self, name="", roles=None, pictures=True, sounds=True):
        """Make the mode of the plan shown. *name* and *roles* ({role: words}) are as the person left them."""
        if self._vw_job or self._vw_plan is None:
            return False
        plan = copy.deepcopy(self._vw_plan)
        plan["name"] = " ".join(str(name or "").split())[:40] or plan["name"]
        for r, text in (roles or {}).items():
            text = " ".join(str(text or "").split())[:160]
            if r not in FW.LABELS:
                continue
            if text:
                why = picture_maker.refusal(text) if pictures else ""
                if why:
                    self._vw_set(error=why)
                    return False
                plan["roles"][r] = text
            else:
                plan["roles"].pop(r, None)
        plan["missing"] = [r for r in FW.NEEDS[plan["kind"]] if r not in plan["roles"]]
        if plan["kind"] == "chase" and not {"ENEMY", "DANGER"} & set(plan["roles"]) \
                and (plan.get("lives") or "PICKUP" not in plan["roles"]):
            plan["missing"].append("ENEMY")
        pictures = bool(pictures) and not picture_maker.problem()
        sounds = bool(sounds) and not sound_maker.problem()
        stage = os.path.join(self._tmpdir(), "words-%d" % int(time.time() * 1000))
        os.makedirs(os.path.join(stage, "mode"))
        doc, art, todo = FW.build(plan, "words", plan["name"])
        FW.write_files(os.path.join(stage, "mode"), doc, art)
        job = self._vw_job = {"stop": threading.Event(), "go": "make", "source": plan["name"], "began": time.monotonic(),
                              "project": self._folder()}
        todo = todo if pictures else []
        made = FW.sounds_of(plan) if sounds else {}
        label = dict(FW.LABELS)
        rows = [{"label": label[p["role"]], "text": p["text"], "state": "wait", "path": "", "why": "", "kind": "picture"}
                for p in todo] + [{"label": SOUND_WORDS[k], "text": t[0], "state": "wait", "path": "", "why": "",
                                   "kind": "sound"} for k, t in made.items()]
        self._vw_set(state="make", said="Getting ready…", left="", pct=0, error="", pics=rows, stopping=False,
                     plan=dict(self.get("words")["plan"], name=plan["name"]))
        self._vw_start(job, lambda: self._vw_work(job, plan, doc, stage, todo, made))
        return True

    def _vw_work(self, job, plan, doc, stage, todo, made):
        mode_dir, stop = os.path.join(stage, "mode"), job["stop"].is_set
        rows = copy.deepcopy(self.get("words")["pics"])
        cost = [A_PICTURE[picture_maker.engine() is picture_maker.CARD]] * len(todo) \
            + [sound_maker.estimate(t[1], 1) for t in made.values()]
        whole, began = float(sum(cost) or 1), [None]
        why = []

        def post(**kw):
            kw = copy.deepcopy(kw)
            self.ctx.loop.post(lambda: self._vw_job is job and not job.get("over") and self._vw_moved(**kw))

        def say(said, n=0, share=0.0):
            at = (sum(cost[:n]) + share * (cost[n] if n < len(cost) else 0)) / whole
            if began[0] is None and share > 0:
                began[0] = (time.monotonic(), at)
            left = ""
            if began[0] is not None and at - began[0][1] > 0.04:
                left = _about((time.monotonic() - began[0][0]) / (at - began[0][1]) * (1 - at))
            now = (said, int(100 * at), left)
            if job.get("said") != now:
                job["said"] = now
                post(said=said, pct=now[1], left=left)

        def fetch(what):
            def told(done, total):
                pct = int(100 * done / max(1, total))
                if job.get("fetch") != (what, pct):
                    job["fetch"] = (what, pct)
                    post(said="Downloading the %s: %.1f of %.1f GB" % (what, done / 1e9, total / 1e9), pct=pct, left="")
            return told

        def log(text, level="info"):
            self.ctx.loop.post(lambda: self.log(text, level))

        def row(n, **kw):
            rows[n].update(kw)
            post(pics=rows)

        mode_writer.release()                                   # its memory is wanted for the painting
        try:
            if todo:
                self._vw_paint(job, plan, doc, stage, todo, stop, fetch, log, say, row, why)
            for n, (which, (text, seconds)) in enumerate(made.items(), len(todo)):
                kind = sound_maker.MUSIC if which == "music" else sound_maker.EFFECT
                if stop():
                    break
                row(n, state="work")
                try:
                    bad = sound_maker.refusal(text)
                    if bad:
                        raise sound_maker.MakeError(bad)
                    files = sound_maker.ensure(kind, fetch("sound maker"), stop, log)
                    say("Making a sound: %s" % SOUND_WORDS[which].lower(), n)
                    folder = os.path.join(stage, "sound-" + which)
                    os.makedirs(folder, exist_ok=True)
                    wav = sound_maker.make(text, seconds, folder, files, random.randrange(1 << 31), cancel=stop, count=1,
                                           kind=kind, progress=lambda share, left, n=n, which=which: say(
                                               "Making a sound: %s" % SOUND_WORDS[which].lower(), n, share))[0]
                    WA.put_sound(mode_dir, doc, plan, which, wav)
                    row(n, state="done", path=wav)
                except sound_maker.Cancelled:
                    break
                except (sound_maker.MakeError, OSError, ValueError) as e:
                    row(n, state="kept", why=str(e))
                    why.append("No %s sound was made: %s" % (SOUND_WORDS[which].lower(), e))
        except picture_maker.Cancelled:
            pass
        except Exception as e:                                  # noqa: BLE001 - said in the window; what is made is kept
            why.append(str(e) or type(e).__name__)
        for r in rows:
            if r["state"] in ("wait", "work"):
                r.update(state="kept", why=r["why"] or "not made")
        self.ctx.loop.post(lambda: self._vw_end(job, plan, doc, stage, rows, why))

    def _vw_paint(self, job, plan, doc, stage, todo, stop, fetch, log, say, row, why):
        files = picture_maker.ensure(fetch("picture maker"), stop, log)
        cutter = cutout.ensure(fetch("background remover"), stop, log)
        other = claim_cutter(job)
        while other and not stop():                             # one file at a time is cut out in the whole app
            say("Waiting for %s, whose background is being removed" % other)
            time.sleep(0.5)
            other = claim_cutter(job)
        if stop():
            raise picture_maker.Cancelled()
        log("Painting %d pictures for %s with the %s." % (len(todo), plan["name"], "graphics card" if files.card
                                                         else "processor"))
        at = [0]

        def make(words, size, folder, seed, progress, cancel):
            row(at[0], state="work")
            say("Painting picture %d of %d" % (at[0] + 1, len(todo)), at[0])
            out = []
            picture_maker.make(words, size, folder, files, seed, count=1, cancel=cancel,
                               on_picture=lambda _n, path, _cut: out.append(path),
                               progress=(lambda share, _left: progress(share)) if progress else None)
            return out[0]

        def done(n, shown, bad):
            at[0] = n + 1
            if bad:
                why.append("%s %s." % (todo[n]["text"][:1].upper() + todo[n]["text"][1:], bad))
            row(n, state="kept" if bad else "done", path=shown, why=bad)

        try:
            with cutout.Running(cutter, stop, log) as helper:
                WA.paint(os.path.join(stage, "mode"), doc, plan, todo, stage, make, helper.mask,
                         seed=random.randrange(1 << 30), cancel=stop, done=done,
                         progress=lambda n, share: say("Painting picture %d of %d" % (n + 1, len(todo)), n, share))
        except Exception:
            if stop():                                          # the cutter's own way of being stopped
                raise picture_maker.Cancelled() from None
            raise
        finally:
            free_cutter(job)

    @rpc
    def vw_stop(self):
        """Stop. Of a mode being made, what is done is kept and the rest stays drawn shapes."""
        job = self._vw_job
        if not job:
            return False
        job["stop"].set()
        self._vw_set(stopping=True, said="Stopping…")
        return True

    def _vw_end(self, job, plan, doc, stage, rows, why):
        if self._vw_job is not job:
            return
        self._vw_job, job["over"] = None, True
        self._vw_ready = (plan, doc, stage)
        self._vw_set(pics=rows, said="", left="", pct=100, stopping=False)
        for w in why:
            self.log(w, "warning")
        if self._folder() != job["project"]:
            self._vw_set(state="done", slug="", ready=True,
                         error="%s is made, but another project is open now. Open the one it is for, or add it to this one."
                         % plan["name"])
            dock_of(self).end("vmwords", failed=True, reopen=self._vw_reopen_ready)
            return
        self._vw_keep(why)

    def _vw_reopen_ready(self):
        if not dock_of(self).show(self.ns):
            return "Open a project with the Video modes tab first."
        self._vw_set(open=True)
        return ""

    @rpc
    def vw_keep(self):
        """Put the mode that is made into the project that is open now."""
        return self._vw_keep([]) if self._vw_ready and not self._vw_job else False

    def _vw_keep(self, why):
        plan, doc, stage = self._vw_ready
        seen = bool(self.get("words")["open"])

        def fill(mode_dir, doc_path):
            """The made mode over the one just started there, under that one's own id."""
            from ..core.video_mode import document as D
            new = dict(copy.deepcopy(doc), id=D.load(doc_path)["id"])
            for sub in ("art", "sound"):
                shutil.rmtree(os.path.join(mode_dir, sub), ignore_errors=True)
                if os.path.isdir(os.path.join(stage, "mode", sub)):
                    shutil.copytree(os.path.join(stage, "mode", sub), os.path.join(mode_dir, sub))
            D.save(doc_path, new)
        try:
            slug = self._make_mode(plan["name"], plan["kind"], fill=fill, show=seen)
            bad = "" if slug else "Open a project on the Extract tab first, then add the mode to it."
        except (OSError, ValueError) as e:
            slug, bad = "", str(e)
        if bad:
            self._vw_set(state="done", slug="", ready=True, error=bad)
            dock_of(self).end("vmwords", failed=True, reopen=self._vw_reopen_ready)
            return False
        self._vw_forget()
        self._vw_set(state="done", slug=slug, ready=False, error="", said="", notes=why)
        self.log("Made the video mode %s." % plan["name"], "info")
        dock_of(self).end("vmwords")
        if seen and not why:
            self._vw_edit(slug)
        return True

    @rpc
    def vw_edit(self):
        """Open the mode just made in the editor."""
        return not self._vw_edit((self.get("words") or {}).get("slug", ""))

    def _vw_edit(self, slug):
        if not slug or not os.path.isfile(self._doc_path(slug)):
            return "That video mode is not in the project that is open."
        if slug != self._slug:
            self.select(slug)
        dock_of(self).gone("vmwords")
        self.set(words=dict(_ASK), go={"slug": slug, "n": (self.get("go") or {}).get("n", 0) + 1})
        return ""

    def _vw_forget(self):
        self._vw_plan = None
        if self._vw_ready:
            shutil.rmtree(self._vw_ready[2], ignore_errors=True)
            self._vw_ready = None
