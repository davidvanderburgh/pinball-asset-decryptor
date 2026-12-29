"""A Direct-SD read or write with only its card work elevated (PAD-2232).

Reading or writing a card in the reader (Direct-SD / Direct-SSD) needs
Windows Administrator rights: the raw ``\\\\.\\PHYSICALDRIVEn`` handle, and
for JJP / DP the ``wsl --mount`` and ``Set-Disk -IsOffline`` calls, are all
refused to an unelevated program.  PAD used to answer that by restarting the
whole app as administrator (PAD-1563), and that cannot work while the window
is WebView2: WebView2 never runs elevated.  An elevated host has the runtime
start a non-elevated browser through explorer, and when that hand-off fails
(over-the-shoulder UAC, where the browser runs as another user than the
elevated AppData belongs to, or explorer refusing it) the runtime stops with
"Microsoft Edge can't read and write to its data directory" (TazDevl, PAD-2231
and PAD-2232; Microsoft's WebView2Feedback #3458).

So the window stays as it started and the pipeline runs in the elevated
helper the card flash already uses (:mod:`core.elevated_flash`,
``--flash-helper <ipc_dir>``): the app side builds the same pipeline it always
did (its attributes stay readable), and :class:`ElevatedPipeline` stands in for
it, re-creating it in the helper from the manufacturer key, era, factory name
and the factory's arguments, and relaying every callback back over the IPC
folder.  One UAC prompt per run, like a flash.

Shared layer: no maker or era gate.  Only the platform gate in
:func:`needs_elevated_job` decides, and it says why.
"""

import json
import math
import os
import sys
import threading
import time

from .admin import is_admin

#: the factories whose pipelines read or write the card in the reader
FACTORIES = ("make_direct_ssd_extract_pipeline",
             "make_direct_ssd_write_pipeline",
             "make_install_to_disk_pipeline")

#: the events file: one JSON line per callback, in the order they were made
_EVENTS = "events.jsonl"
_CANCEL = "cancel"
#: the files somebody pressed Play on during an Extract, a JSON string a line
_WANTS = "wants.jsonl"
_RESULT = "result.json"
_POLL_SECS = 0.15
#: progress ticks the helper keeps back (the newest is always sent before the next other event and at the end)
_PROGRESS_MIN_INTERVAL = 0.1

#: the app side's own attributes; everything else is read off the pipeline it built
_OWN = frozenset(("_shadow", "_job", "_cbs", "_cancelled", "_cancel_path", "_ended", "_attrs",
                  "_feed", "_ipc", "_staging", "_floor", "_steps_done"))
#: names the stand-in never lends from the pipeline it built: a plan started on that one would never see the run
#: (:meth:`ElevatedPipeline.begin_plan` is its own, for the checks and conversions before the card work)
_NOT_LENT = frozenset(("use_plan", "plan_phases", "progress_plan", "end_plan", "plan_step", "plan_skip"))


def needs_elevated_job():
    """Whether a Direct-SD run has to put its card work in the elevated helper."""
    # parity: Windows gates whole-disk access behind UAC; macOS and Linux pipelines ask for the password themselves
    if sys.platform != "win32":
        return False
    return not is_admin()


def make_pipeline(mfr, factory, args, kwargs, log_cb, phase_cb, progress_cb, done_cb):
    """``getattr(mfr, factory)(*args, log_cb, phase_cb, progress_cb, done_cb, **kwargs)``, the pipeline the app
    runs: that pipeline itself when this process may touch the card, else an :class:`ElevatedPipeline` that runs
    the same one in the elevated helper.  A factory that refuses (a Spike 3 card is not written in place) raises
    here, before any prompt."""
    kwargs = dict(kwargs or {})
    real = getattr(mfr, factory)(*args, log_cb, phase_cb, progress_cb, done_cb, **kwargs)
    if factory not in FACTORIES or not needs_elevated_job():
        return real
    return ElevatedPipeline(mfr, factory, args, kwargs, real, log_cb, phase_cb, progress_cb, done_cb)


# ---------------------------------------------------------------------------
# JSON for the factory's arguments (sets of names go across as tagged lists)
# ---------------------------------------------------------------------------

def _encode(value):
    if isinstance(value, (set, frozenset)):
        return {"__set__": sorted(_encode(v) for v in value)}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items()}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return os.fspath(value) if hasattr(value, "__fspath__") else str(value)


def _decode(value):
    if isinstance(value, dict):
        if set(value) == {"__set__"}:
            return frozenset(_decode(v) for v in value["__set__"])
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# App side
# ---------------------------------------------------------------------------

class ElevatedPipeline:
    """Stands in for a Direct-SD pipeline whose card work runs in the elevated helper.

    ``run`` (on the app's worker thread, as any pipeline's) asks Windows once, relays the helper's log, phase,
    progress, step and keyed log lines to the app's callbacks, and ends with exactly one ``done``: the helper's
    own, or a plain failure when the prompt was declined or the helper never reported.  ``cancel`` reaches the
    pipeline in the helper.  Any other attribute reads off the pipeline the app side built."""

    def __init__(self, mfr, factory, args, kwargs, shadow, log_cb, phase_cb, progress_cb, done_cb):
        era = None
        current = getattr(mfr, "current_era", None)
        if callable(current):
            era = current()
        self._shadow = shadow
        self._job = {"mode": "pipeline", "mfr": mfr.key, "era": era, "factory": factory,
                     "args": _encode(list(args)), "kwargs": _encode(kwargs)}
        self._cbs = {"log": log_cb, "phase": phase_cb, "progress": progress_cb, "done": done_cb,
                     "log_line": None, "step": None, "card": None}
        self._cancelled = False
        self._cancel_path = None
        self._ended = False
        self._attrs = {}
        self._feed = None
        self._ipc = None
        self._staging = None
        self._floor = 0.0
        self._steps_done = 0

    def __setattr__(self, name, value):
        # the app sets a few things on a pipeline after making it (restore_project): the helper's copy gets them too
        if name in _OWN:
            object.__setattr__(self, name, value)
            return
        setattr(self._shadow, name, value)
        self._attrs[name] = value

    def __getattr__(self, name):
        if name in _OWN or name in _NOT_LENT:
            raise AttributeError(name)
        return getattr(self._shadow, name)

    def set_log_line_cb(self, cb):
        self._cbs["log_line"] = cb

    def set_step_cb(self, cb):
        self._cbs["step"] = cb
        if hasattr(self._shadow, "set_step_cb"):
            self._shadow.set_step_cb(cb)

    def begin_plan(self):
        """The Write's plan for the checks and conversions the app makes before the card work (PAD-2610).  The app
        side's copy has the same steps as the helper's, so it counts the first ones here; :meth:`run` closes it, and
        the helper's own plan goes on from the step after them."""
        begin = getattr(self._shadow, "begin_plan", None)
        self._staging = begin() if begin is not None else None
        return self._staging

    def _end_staging(self):
        """The app side's plan stops (its watchdog would creep the bar against the helper's).  The helper's plan has
        only the card work: its bar fills what is left of this one, and its steps are numbered on from these."""
        adapter, self._staging = self._staging, None
        if adapter is None or adapter.over:
            return
        adapter.close()
        self._floor, self._steps_done = adapter.plan.fraction, adapter.plan.number

    def set_card_cb(self, cb):
        self._cbs["card"] = cb

    def set_feed(self, feed):
        """The app's record of a running Extract (core/extract_feed.py): the helper keeps the real one, this
        one follows it."""
        self._feed = feed
        feed.follow(self._ask)
        self._job["feed"] = feed.folder

    def _ask(self, rel):
        if self._ipc:
            try:
                with open(os.path.join(self._ipc, _WANTS), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rel) + "\n")
            except OSError:
                pass

    def cancel(self):
        self._cancelled = True
        if self._cancel_path:
            _touch(self._cancel_path)

    def _done(self, ok, summary):
        if self._ended:
            return
        self._ended = True
        self._cbs["done"](bool(ok), summary)

    def _dispatch(self, rec):
        name, args = rec.get("cb"), rec.get("a") or []
        if name == "done":
            self._done(*args[:2])
            return
        if name == "feed":
            if self._feed is not None:
                self._feed.heard(*args)
            return
        if name == "progress" and self._floor and len(args) >= 2 and args[1] and args[1] > 0:
            at = self._floor + (1.0 - self._floor) * min(max(args[0] / args[1], 0.0), 1.0)
            args = [min(math.ceil(at * args[1]), args[1]), args[1]] + args[2:]
        if name == "step" and self._steps_done and len(args) >= 2:
            args = [args[0] + self._steps_done, args[1] + self._steps_done] + args[2:]
        cb = self._cbs.get(name)
        if cb is None and name == "log_line" and len(args) >= 2:
            self._cbs["log"](args[1], args[2] if len(args) > 2 else "info")
            return
        if cb is not None:
            cb(*args)

    def run(self):
        from . import elevated_flash as ef
        log = self._cbs["log"]
        ipc = None
        self._end_staging()
        try:
            log("Windows asks for administrator permission now, for the work on the card. PAD stays open as it "
                "is.", "info")
            ipc = ef._ipc_dir("pad_job_")
            with open(os.path.join(ipc, ef._JOB), "w", encoding="utf-8") as f:
                json.dump(dict(self._job, attrs=_encode(self._attrs)), f)
            self._ipc = ipc
            self._cancel_path = os.path.join(ipc, _CANCEL)
            if self._cancelled:
                _touch(self._cancel_path)
            run = ef._spawn_elevated_helper(ipc)
            if run is None:
                self._done(False, "Windows could not be asked for administrator permission, so the card was "
                                  "not touched.")
                return
            events = os.path.join(ipc, _EVENTS)
            offset = 0
            while run.poll() is None:
                offset = self._drain(events, offset)
                time.sleep(_POLL_SECS)
            offset = self._drain(events, offset)
            if self._ended:
                return
            if run.declined:
                self._done(False, "Administrator permission was declined, so the card was not touched.")
                return
            result = ef._read_json(os.path.join(ipc, _RESULT)) or {}
            detail = (result.get("error") or (run.stderr or "")).strip()
            self._done(False, "The card work stopped before it finished (code %s).%s"
                       % (run.exit_code, ("\n\n" + detail) if detail else ""))
        except Exception as e:                          # noqa: BLE001 - the run must end with a done
            import traceback
            try:
                log("Unexpected error: %s" % e, "error")
                log(traceback.format_exc().rstrip(), "error")
            except Exception:                           # noqa: BLE001
                pass
            self._done(False, "Unexpected error: %s" % e)
        finally:
            if ipc:
                ef._rmtree_quiet(ipc)

    def _drain(self, path, offset):
        lines, offset = _read_new_lines(path, offset)
        for line in lines:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            self._dispatch(rec)
        return offset


def _read_new_lines(path, offset):
    """The whole lines added to *path* since byte *offset*, and the offset after them (a line still being
    written waits for the next call)."""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset
    chunk = data[:end + 1]
    return [ln.decode("utf-8", "replace") for ln in chunk.splitlines() if ln.strip()], offset + len(chunk)


def _touch(path):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("cancel")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Helper side (elevated)
# ---------------------------------------------------------------------------

def run_in_helper(job, ipc):
    """The helper's ``"mode": "pipeline"``: the manufacturer and pipeline re-created from *job*, run here, every
    callback written to ``events.jsonl``.  Returns 0 always: ``result.json`` and the ``done`` event are the
    truth."""
    from .elevated_flash import _write_json_atomic
    events = os.path.join(ipc, _EVENTS)
    cancel_path = os.path.join(ipc, _CANCEL)
    lock = threading.Lock()
    state = {"pending": None, "card": None, "last": 0.0, "done": False}

    def _write(name, args):
        line = json.dumps({"cb": name, "a": _encode(list(args))})
        with open(events, "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()

    def _flush_progress():
        card, state["card"] = state["card"], None
        if card is not None:
            _write("card", (card,))
        pending, state["pending"] = state["pending"], None
        if pending is not None:
            _write("progress", pending)
            state["last"] = time.monotonic()

    def emit(name, *args):
        with lock:
            _flush_progress()
            _write(name, args)

    def on_card(snapshot):
        with lock:
            state["card"] = snapshot         # goes out with the next progress, log line or phase

    def progress(*args):
        with lock:
            state["pending"] = args
            now = time.monotonic()
            done, total = (list(args) + [0, 0])[:2]
            finished = isinstance(done, (int, float)) and isinstance(total, (int, float)) and total and done >= total
            if finished or now - state["last"] >= _PROGRESS_MIN_INTERVAL:
                _flush_progress()

    feed = None

    def done(ok, summary=""):
        state["done"] = True
        if feed is not None:
            feed.finish(bool(ok))
        emit("done", bool(ok), summary)

    try:
        from .registry import get_manufacturer, load_plugins
        load_plugins()
        mfr = get_manufacturer(job.get("mfr"))
        if mfr is None:
            raise RuntimeError("No manufacturer %r in this copy of PAD." % job.get("mfr"))
        era = job.get("era")
        if era and callable(getattr(mfr, "set_era", None)):
            mfr.set_era(era)
        factory = job.get("factory")
        if factory not in FACTORIES:
            raise RuntimeError("Not a card job: %r." % factory)
        args = _decode(job.get("args") or [])
        kwargs = _decode(job.get("kwargs") or {})
        pipeline = getattr(mfr, factory)(
            *args, lambda *a: emit("log", *a), lambda *a: emit("phase", *a), progress, done, **kwargs)
        for name, value in (_decode(job.get("attrs") or {})).items():
            setattr(pipeline, name, value)
        if hasattr(pipeline, "set_log_line_cb"):
            pipeline.set_log_line_cb(lambda *a: emit("log_line", *a))
        if hasattr(pipeline, "set_step_cb"):
            pipeline.set_step_cb(lambda *a: emit("step", *a))
        if hasattr(pipeline, "set_card_cb"):
            pipeline.set_card_cb(on_card)
        if job.get("feed") and hasattr(pipeline, "set_feed"):
            from .extract_feed import RelayFeed
            feed = RelayFeed(job["feed"], lambda *a: emit("feed", *a))
            pipeline.set_feed(feed)

        stop = threading.Event()

        def _watch_app():
            wants, offset = os.path.join(ipc, _WANTS), 0
            while not stop.wait(_POLL_SECS):
                if feed is not None:
                    lines, offset = _read_new_lines(wants, offset)
                    for line in lines:
                        feed.want(json.loads(line))
                if os.path.exists(cancel_path):
                    pipeline.cancel()
                    return
        threading.Thread(target=_watch_app, daemon=True).start()
        try:
            pipeline.run()
        finally:
            stop.set()
        with lock:
            _flush_progress()
        if not state["done"]:
            done(False, "The card work ended without a result.")
        _write_json_atomic(os.path.join(ipc, _RESULT), {"ok": True})
    except BaseException as e:                          # noqa: BLE001 - report all
        import traceback
        text = traceback.format_exc()
        try:
            if not state["done"]:
                emit("log", text.rstrip(), "error")
                done(False, "Unexpected error: %s" % (str(e) or repr(e)))
            _write_json_atomic(os.path.join(ipc, _RESULT), {"ok": False, "error": text})
        except Exception:                               # noqa: BLE001
            pass
    return 0
