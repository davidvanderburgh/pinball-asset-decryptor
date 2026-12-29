"""New mode: the box that takes a sentence (PAD-2607; PAD-2630 the other makers). :mod:`..core.mode_writer` does the
work, one sentence at a time and off the page's thread; the mode is made only when nothing of the sentence is missing.

A host is where the mode goes: :class:`_Stern` the card project of a Spike 2 or 3, :class:`_Maker` the open title's mode
folder on every other maker."""
import threading

from ..core import mode_writer
from ..plugins import mode_from_words, title_store
from ..plugins.stern import block_modes as BM
from ..plugins.stern import mode_from_words as MW
from ..plugins.stern import mode_project as MP
from .rpc import rpc

_ASK = {"state": "ask", "said": "", "pct": 0, "lines": "", "missing": [], "notes": [], "name": ""}


class _Stern:
    example, form = "A 30 second hurry-up on the left ramp worth 5 million", False

    def __init__(self, tab):
        self.tab = tab

    def _title(self):
        return self.tab._shown or self.tab._profile

    def ready(self):
        """Whether the box can be shown at all."""
        return bool(self.tab.project()) and not self.tab._refusal()

    def refusal(self):
        if not self.tab.project():
            return MP.NO_PROJECT_HELP
        return self.tab._refusal() or ("" if self._title() is not None else MP.NO_CARD_HELP)

    def place(self):
        """What the mode is written for: a mode is not put anywhere else."""
        p = self._title()
        return self.tab.project(), p.key if p is not None else ""

    def writer(self):
        """``write(text, on_text, cancel)``, for the worker's thread."""
        p, taken = self._title(), MP.start_shots_taken(self.tab.project())
        return lambda text, on_text, cancel: MW.write(text, p, taken, on_text, cancel)

    def save(self, name, made):
        """The mode made and opened -> its name, or ""."""
        slug = self.tab._make_blocks_mode(name or made["name"], program=made)
        return (BM.load(self.tab.project(), slug) or made)["name"] if slug else ""


class _Maker:
    def __init__(self, tab, store, ns, label):
        self.tab, self.store, self.ns, self.label = tab, store, ns, label
        self.card = mode_from_words.Card(ns, title_store.store(store), label) if label else None
        self.form = bool(self.card) and not self.card.blocks
        self.example = "30 seconds, the left ramp scores 5 million" if self.form else _Stern.example

    def ready(self):
        return not self.refusal()

    def refusal(self):
        return "" if self.card and (self.tab.get(self.ns) or {}).get("can_run") else "Pick the game to make modes for first."

    def place(self):
        return self.store, self.label

    def writer(self):
        return self.card.write

    def save(self, name, made):
        tab, ns = self.tab, self.ns
        fn = self.card.save(name or made["name"], made)
        setattr(tab, "_%s_file" % ns, fn)
        getattr(tab, ns + "_refresh")()
        if ns == "jjp" and made["program"] is not None:         # its blocks are built into C++, as New mode does
            tab.jjp_build_code()
        return self.card.mod.read_mode(self.label, fn).get("name") or name or made["name"]


class ModeWriterMixin:
    """State: the ``words`` key. ``state`` is ask, work, made or missing. ``offered``: the box is there; ``blocked``:
    why this PC cannot do it; ``size``: what there is to download first."""

    _mw_job = None              # {"stop", "place"} while a sentence is worked on

    def _mw_host(self):
        for store, (on, card, label, _refresh) in self.TITLE_STORES.items():
            got = getattr(self, on)()
            if got and (on != "_proc_on" or card == "_%s_card" % got):
                return _Maker(self, store, card[1:-len("_card")], getattr(self, label))
        return _Stern(self)

    def _mw_set(self, **kw):
        self.set(words=dict(self.get("words") or _ASK, **kw))

    @rpc
    def words_open(self):
        """The step with the box is shown: say whether it can take a sentence, and what that needs first."""
        if self._mw_job:
            return True
        host = self._mw_host() if mode_writer.offered(self.mfr) else None
        if host is None or not host.ready():
            self.set(words=None)
            return False
        n = mode_writer.download_size()
        self.set(words=dict(_ASK, offered=True, blocked=mode_writer.problem(), example=host.example, form=host.form,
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
        host = self._mw_host()
        why = host.refusal()
        if why:
            self._mw_set(state="missing", missing=[why])
            return False
        job = self._mw_job = {"stop": threading.Event(), "place": host.place()}
        write = host.writer()
        self._mw_set(state="work", said="Getting ready…", pct=0, lines="", missing=[], notes=[], name="")
        self._say("writing a mode from: %s" % text)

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
            made, missing, notes = None, [], []
            try:
                mode_writer.ensure(fetched, job["stop"].is_set)
                post(said="Reading your sentence…", pct=0)
                made, missing, notes = write(text, written, job["stop"].is_set)
            except mode_writer.Cancelled:
                return
            except Exception as e:                              # noqa: BLE001 - said in the window
                missing = [str(e) or type(e).__name__]
            self.ctx.loop.post(lambda: self._mw_end(job, str(name or "").strip(), made, missing, notes))
        job["thread"] = threading.Thread(target=work, daemon=True, name="pad-write-mode")
        job["thread"].start()
        return True

    def _mw_end(self, job, name, made, missing, notes):
        if self._mw_job is not job:
            return
        self._mw_job = None
        host, saved = self._mw_host(), ""
        if made and host.place() != job["place"]:
            made, missing = None, ["The project was changed while the mode was being written. Write it again."]
        if made:
            try:
                saved = host.save(name, made)
            except (OSError, ValueError) as e:                  # the game's own check of a mode, or the drive
                missing = [str(e)]
        if saved:
            self._mw_set(state="made", said="", notes=list(notes), name=saved, size="")
        else:
            self._mw_set(state="missing", said="", size="",
                         missing=list(missing) or ["The mode could not be saved."])
            self._say("no mode was made: %s" % " ".join(missing))
