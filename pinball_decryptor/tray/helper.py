"""What a phone asks of the machine itself while PAD is closed: a button, its screen, whether a game is on (PAD-2776).

That needs the connection to the machine and the code for every maker's games. It runs in a process of its own, so PAD in
the tray stays small; :class:`Hands` starts it at the first question and ends it after a minute without one.

Each message is a length, its JSON and, for a picture, ``bytes`` more."""

import json
import os
import struct
import subprocess
import sys
import threading

IDLE = 60.0
SLOW = "The machine did not answer in time. Try again."


def _write(f, doc, data=b""):
    if data:
        doc = dict(doc, bytes=len(data))
    body = json.dumps(doc).encode("utf-8")
    f.write(struct.pack(">I", len(body)) + body + data)
    f.flush()


def _read(f):
    """``(doc, data)``, or None at the end."""
    head = f.read(4)
    if len(head) < 4:
        return None
    doc = json.loads(f.read(struct.unpack(">I", head)[0]).decode("utf-8"))
    return doc, f.read(doc["bytes"]) if doc.get("bytes") else b""


# ------------------------------------------------------------------------------------------------ the helper
def main():
    """The helper: questions on stdin, answers on stdout, until stdin ends."""
    out, lock = os.fdopen(os.dup(sys.stdout.fileno()), "wb"), threading.Lock()
    sys.stdout = open(os.devnull, "w")                      # noqa: SIM115 - what the tools print is no answer
    from ..core import machine_hands
    state = {"live": None}

    def say(doc, data=b""):
        with lock:
            try:
                _write(out, doc, data)
            except OSError:
                os._exit(0)                                 # the tray is gone

    def stop():
        live, state["live"] = state["live"], None
        if live is not None:
            live["stop"] = True

    def pictures(live, number):
        seq = 0
        while True:
            with live["cond"]:
                live["cond"].wait_for(lambda: live["seq"] != seq or live["done"])
                done, seq, jpeg = live["done"], live["seq"], live["jpeg"]
            if done:
                return say({"live": number, "done": True, "why": live["why"]})
            say({"live": number}, jpeg)

    def work(doc):
        do = doc["do"]
        if do == "press":
            live = state["live"]
            shared = live.get("machine") if live and not live["done"] and live["address"] == doc["address"] else None
            return say({"re": doc["id"], "got": machine_hands.press(doc["address"], doc["name"], doc["sure"], shared)})
        say({"re": doc["id"], "got": machine_hands.playing(doc["address"])})

    while True:
        try:
            got = _read(sys.stdin.buffer)
        except (OSError, ValueError):
            got = None
        if got is None:
            stop()
            return 0
        doc = got[0]
        if doc["do"] == "unwatch":
            stop()
        elif doc["do"] == "watch":
            stop()
            live = state["live"] = dict(cond=threading.Condition(), seq=0, jpeg=None, raw=None, geo=None, done=False, stop=False,
                                        machine=None, address=doc["address"], why="")
            threading.Thread(target=machine_hands.watch, args=(live,), daemon=True).start()
            threading.Thread(target=pictures, args=(live, doc["live"]), daemon=True).start()
        else:
            threading.Thread(target=work, args=(doc,), daemon=True).start()


# ------------------------------------------------------------------------------------------------ the tray's side
def command():
    from . import HELPER, launch
    return launch.program(quiet=True) + [HELPER]


class Hands:
    def __init__(self, cmd=command, idle=IDLE):
        self._cmd, self._idle = cmd, idle
        self._lock, self._proc, self._timer = threading.RLock(), None, None
        self._n, self._asked, self._live = 0, {}, None      # _live: (number, the live view it fills)

    def _send(self, doc):
        """Under the lock. Starts the helper when there is none."""
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(self._cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            threading.Thread(target=self._hear, args=(self._proc,), daemon=True, name="pad-tray-helper").start()
        _write(self._proc.stdin, doc)
        self._rest()

    def _rest(self):
        """Under the lock: the minute without a question starts again."""
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self._idle, self._end_idle)
        self._timer.daemon = True
        self._timer.start()

    def _end_idle(self):
        with self._lock:
            if self._asked or self._live is not None:
                self._rest()
            else:
                self.close()

    def close(self):
        with self._lock:
            proc, self._proc = self._proc, None
            if self._timer is not None:
                self._timer.cancel()
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _hear(self, proc):
        try:
            while True:
                got = _read(proc.stdout)
                if got is None:
                    break
                doc, data = got
                if "re" in doc:
                    wait = self._asked.get(doc["re"])
                    if wait is not None:
                        wait["got"] = doc["got"]
                        wait["event"].set()
                    continue
                number, live = self._live or (0, None)
                if live is None or doc.get("live") != number:
                    continue
                with live["cond"]:
                    if doc.get("done"):
                        live["why"], live["done"] = doc["why"], True
                    else:
                        live["jpeg"] = data
                        live["seq"] += 1
                    live["cond"].notify_all()
                if doc.get("done"):
                    with self._lock:
                        if self._live and self._live[1] is live:
                            self._live = None
        except (OSError, ValueError, KeyError, struct.error):
            pass
        with self._lock:
            mine = self._proc is proc or self._proc is None
            waits = list(self._asked.values()) if mine else []
            live = self._live[1] if mine and self._live else None
            if mine:
                self._proc = self._live = None
        for wait in waits:
            wait["event"].set()
        if live is not None:
            with live["cond"]:
                live["done"] = True
                live["cond"].notify_all()
        proc.wait()

    def _ask(self, timeout, **doc):
        wait = {"event": threading.Event()}
        with self._lock:
            self._n += 1
            number = self._n
            self._asked[number] = wait
            try:
                self._send(dict(doc, id=number))
            except OSError:
                self._asked.pop(number, None)
                return None
        try:
            wait["event"].wait(timeout)
            return wait.get("got")
        finally:
            self._asked.pop(number, None)

    def press(self, address, name, sure=False):
        """As core/machine_hands.py ``press``."""
        got = self._ask(45.0, do="press", address=address, name=name, sure=bool(sure))
        return tuple(got) if got else (SLOW, "err", "")

    def playing(self, address):
        return self._ask(20.0, do="playing", address=address)

    def watch(self, live):
        """Fill *live* with the screen of ``live['address']`` until :meth:`unwatch`."""
        with self._lock:
            self._n += 1
            self._live = self._n, live
            try:
                self._send({"do": "watch", "address": live["address"], "live": self._n})
            except OSError:
                live["done"], live["why"], self._live = True, SLOW, None

    def unwatch(self, live):
        with self._lock:
            if self._live is None or self._live[1] is not live:
                return
            self._live = None
            try:
                self._send({"do": "unwatch"})
            except OSError:
                pass
        with live["cond"]:
            live["done"] = True
            live["cond"].notify_all()
