"""PAD-2708 One model process that works on several lines at once.

A model that translates or speaks one line gains next to nothing from more than two threads: the other cores stood idle
while the lines waited for each other.  Here the lines go side by side, each run by itself, so every line comes out exactly
as it does alone (lines sharing a batch do not: the model's rounding and padding depend on what else is in it).
"""

import json
import os
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from .transcribe_worker import WhisperWorker, send_reply


def lanes(cpus=None):
    """``(lines at once, threads for each)`` on this computer.  Measured: 8 lines on 2 threads each are about 3 times as
    fast as one line on 4 on an 8-core processor, and one line by itself is spoken no slower on 2 than on 4."""
    cpus = cpus or os.cpu_count() or 2
    return max(1, min(8, cpus // 2)), 2 if cpus >= 4 else 1


# -- the app's side ---------------------------------------------------------------

class LinesWorker(WhisperWorker):
    """A worker several threads may ask at the same time.  The answers come back in any order."""

    def __init__(self, module, flag, *args):
        self._send, self._state = threading.Lock(), threading.Lock()
        self._waiting, self._last, self._gone = {}, 0, ""
        super().__init__(module, flag, *args)
        threading.Thread(target=self._read, daemon=True, name="pad-lines").start()

    def _read(self):
        """Hand each answer to whoever waits for it, until the process ends."""
        try:
            while True:
                reply = self._receive()
                with self._state:
                    asked = self._waiting.pop(reply.pop("id"))
                asked.set_result(reply)
        except Exception as exc:                                # noqa: BLE001 - whatever it is, nobody may wait for ever
            with self._state:
                self._gone = str(exc) or exc.__class__.__name__
                left, self._waiting = self._waiting, {}
            for asked in left.values():
                asked.set_exception(self.error_type(self._gone))

    def request(self, payload):
        """The worker's answer to *payload* (a dict).  Raises ``error_type`` when its process is gone."""
        asked = Future()
        with self._state:
            if self._gone:
                raise self.error_type(self._gone)
            self._last += 1
            me = self._last
            self._waiting[me] = asked
        try:
            with self._send:
                self.process.stdin.write(json.dumps(dict(payload, id=me)) + "\n")
                self.process.stdin.flush()
        except (OSError, ValueError) as exc:                    # ValueError: closed under us
            with self._state:
                self._waiting.pop(me, None)
            raise self.error_type(f"Could not send request to the {self.name}: {exc}") from exc
        return asked.result()


class Lines:
    """The one :class:`LinesWorker` that *start()* makes, started at the first line and kept until :meth:`close`.

    A process that dies takes every line it was working on with it.  Each of them is then asked once more with nothing
    beside it, so the line that killed it fails alone."""

    def __init__(self, start, error_type, stopped):
        self._start, self._error, self._stopped = start, error_type, stopped
        self._lock = threading.Lock()               # starting and ending the process
        self._worker = None
        self._closed = False
        self._starts, self._why = 0, ""             # the last try to start it, and what went wrong
        self._turn = threading.Condition()
        self._busy, self._again, self._alone = 0, 0, False

    def _get(self):
        starts = self._starts
        with self._lock:
            if self._closed:
                raise self._error(self._stopped)
            if self._worker is None:
                if self._starts != starts and self._why:        # it failed while this line waited to try the same
                    raise self._error(self._why)
                self._why = ""
                try:
                    self._worker = self._start()
                except self._error as exc:
                    self._why = str(exc)
                    raise
                finally:
                    self._starts += 1
            return self._worker

    def _request(self, worker, payload):
        try:
            return worker.request(payload)
        except self._error:
            with self._lock:
                if self._worker is worker:
                    self._worker = None
                    worker.close()
                if self._closed:
                    raise self._error(self._stopped) from None
            raise

    def ask(self, payload):
        """The worker's answer to *payload*."""
        with self._turn:
            self._turn.wait_for(lambda: not self._again)
            self._busy += 1
        again = False
        try:
            worker = self._get()                                # one that will not start is not the line's fault
            try:
                return self._request(worker, payload)
            except self._error:
                if self._closed:
                    raise
                again = True
        finally:
            with self._turn:
                self._busy -= 1
                self._again += again
                self._turn.notify_all()
        with self._turn:
            self._turn.wait_for(lambda: not self._busy and not self._alone)
            self._alone = True
        try:
            return self._request(self._get(), payload)
        finally:
            with self._turn:
                self._alone = False
                self._again -= 1
                self._turn.notify_all()

    def close(self):
        """End the process, now, also in the middle of lines."""
        self._closed = True
        worker = self._worker
        if worker is not None:
            try:
                worker.process.kill()
            except OSError:
                pass
        with self._lock:
            if self._worker is not None:
                self._worker.close()
                self._worker = None


# -- the worker's side ------------------------------------------------------------

def answer_lines(answer, wrong):
    """Read asks from stdin until it ends and reply to each with the dict *answer(ask)* makes, several at once.  *wrong* is
    the sentence for one that fails, with ``%s`` for why."""
    out = threading.Lock()

    def one(line):
        ask = json.loads(line)
        try:
            got = answer(ask)
        except Exception as exc:                                # noqa: BLE001
            got = {"error": wrong % exc}
        with out:
            send_reply(id=ask["id"], **got)

    with ThreadPoolExecutor(lanes()[0]) as pool:
        for line in sys.stdin:
            pool.submit(one, line)
