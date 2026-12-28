"""New mode, Blocks: the box that takes a sentence (PAD-2607). :mod:`..core.mode_writer` does the work, one sentence
at a time and off the page's thread; the mode is made only when nothing of the sentence is missing."""
import threading

from ..core import mode_writer
from ..plugins.stern import block_modes as BM
from ..plugins.stern import mode_from_words as MW
from ..plugins.stern import mode_project as MP
from .rpc import rpc

_ASK = {"state": "ask", "said": "", "pct": 0, "lines": "", "missing": [], "notes": [], "name": ""}


class ModeWriterMixin:
    """State: the ``words`` key. ``state`` is ask, work, made or missing. ``offered``: the box is there; ``blocked``:
    why this PC cannot do it; ``size``: what there is to download first."""

    _mw_job = None              # {"stop", "project", "title"} while a sentence is worked on

    def _mw_set(self, **kw):
        self.set(words=dict(self.get("words") or _ASK, **kw))

    @rpc
    def words_open(self):
        """The Blocks step is shown: say whether it can take a sentence, and what that needs first."""
        if self._mw_job:
            return True
        if not mode_writer.offered(self.mfr) or not self.project() or self._refusal():
            self.set(words=None)
            return False
        n = mode_writer.download_size()
        self.set(words=dict(_ASK, offered=True, blocked=mode_writer.problem(),
                            size="%.1f GB" % (n / 1e9) if n >= 1e8 else ""))
        return True

    @rpc
    def words_cancel(self):
        """Stop the sentence being worked on. No mode is made of it."""
        job, self._mw_job = self._mw_job, None
        if job:
            job["stop"].set()
            self._mw_set(state="ask", said="", lines="", pct=0)
        return bool(job)

    @rpc
    def words_start(self, text, name=""):
        """Write the mode the sentence *text* asks for; *name* is its name, or "" for one made up from it."""
        now = self.get("words") or {}
        text = " ".join(str(text or "").split())
        if self._mw_job or not now.get("offered") or now.get("blocked") or not text:
            return False
        project, p = self.project(), self._shown or self._profile
        why = MP.NO_PROJECT_HELP if not project else self._refusal()
        if why or p is None:
            self._mw_set(state="missing", missing=[why or MP.NO_CARD_HELP])
            return False
        job = self._mw_job = {"stop": threading.Event(), "project": project, "title": p.key}
        self._mw_set(state="work", said="Getting ready…", pct=0, lines="", missing=[], notes=[], name="")
        self._say("writing a mode from: %s" % text)
        taken = MP.start_shots_taken(project)

        def post(**kw):
            self.ctx.loop.post(lambda: self._mw_job is job and self._mw_set(**kw))

        def fetched(done, total):
            pct = int(100 * done / total)
            if job.get("pct") != pct:
                job["pct"] = pct
                post(said="Downloading the mode writer: %.1f of %.1f GB" % (done / 1e9, total / 1e9), pct=pct)

        def written(lines):
            post(said="Writing the rules…", lines=lines)

        def work():
            program, missing, notes = None, [], []
            try:
                mode_writer.ensure(fetched, job["stop"].is_set)
                post(said="Reading your sentence…", pct=0)
                program, missing, notes = MW.write(text, p, taken, written, job["stop"].is_set)
            except mode_writer.Cancelled:
                return
            except Exception as e:                              # noqa: BLE001 - said in the window
                missing = [str(e) or type(e).__name__]
            self.ctx.loop.post(lambda: self._mw_end(job, str(name or "").strip(), program, missing, notes))
        job["thread"] = threading.Thread(target=work, daemon=True, name="pad-write-mode")
        job["thread"].start()
        return True

    def _mw_end(self, job, name, program, missing, notes):
        if self._mw_job is not job:
            return
        self._mw_job = None
        p = self._shown or self._profile
        if program and (self.project() != job["project"] or p is None or p.key != job["title"]):
            program, missing = None, ["The project was changed while the mode was being written. Write it again."]
        slug = self._make_blocks_mode(name or program["name"], program=program) if program else None
        if slug:
            made = BM.load(job["project"], slug)
            self._mw_set(state="made", said="", notes=list(notes), name=(made or program)["name"], size="")
        else:
            self._mw_set(state="missing", said="", size="",
                         missing=list(missing) or ["The mode could not be saved."])
            self._say("no mode was made: %s" % " ".join(missing))
