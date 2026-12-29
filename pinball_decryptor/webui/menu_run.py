"""The run that reads the game's real service menu, kept waiting between reads (PAD-2596).

A fresh run needs 11 s to reach attract even from the saved boot, so a second page can only be quick off a game that is
already up. ``tools/spike2_emu/menushot.sh`` walks to a page, writes its picture, goes back to attract and waits;
:class:`MenuRun` is the app's end of it. A request goes down its stdin, and closing that stdin is how it is told to
stop - which also happens by itself when the app dies, so no hidden game is left behind.
"""
import json
import queue
import subprocess
import threading
import time

#: how long a game waits for the next page before it stops by itself
IDLE_S = 180
#: the first read may copy a card and boot; one off the waiting game only walks
FIRST_S, NEXT_S = 1800, 120
#: a stop is killgame.sh and the settings' seal: a few seconds
END_S = 40


class MenuRun:
    def __init__(self, proc, key):
        self.proc, self.key = proc, key
        self.last = time.monotonic()
        self.tail = []                  # its last lines, for why it failed
        self._told = []                 # its lines since said() was last asked
        self._answers = queue.Queue()
        self._closing = False
        threading.Thread(target=self._listen, daemon=True, name="menu-run").start()

    def _listen(self):
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                self.tail = (self.tail + [line])[-40:]
                self._told.append(line)
                if line.startswith("SHOT "):
                    self._answers.put(line)
        except (OSError, ValueError):
            pass
        self._answers.put(None)

    def said(self):
        """Its lines since the last time this was asked."""
        told, self._told = self._told, []
        return told

    def alive(self):
        return self.proc.poll() is None

    def can_take(self, key):
        """Is this run waiting, on the very game *key* names?"""
        return not self._closing and self.alive() and self.key == key

    def answer(self, timeout):
        """("ok" | "none" | "fail" | "gone", why) for the read under way. "none": the game was read and does not
        show it (Spike 3, PAD-2627), so there is nothing wrong with the run."""
        try:
            line = self._answers.get(timeout=timeout)
        except queue.Empty:
            return "gone", "it did not answer in %d minutes" % max(1, timeout // 60)
        self.last = time.monotonic()
        if line is None:
            said = [ln for ln in self.tail if "VERDICT" in ln] or self.tail
            return "gone", said[-1][-300:] if said else "no answer"
        word, _sp, why = line[len("SHOT "):].partition(" ")
        return (word if word in ("ok", "none") else "fail"), why

    def ask(self, png, steps):
        """Ask the waiting game for another page: False when it is gone."""
        job = json.dumps({"png": png, "steps": [str(s) for s in steps]}) + "\n"
        try:
            self.proc.stdin.write(job.encode("ascii"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    def end(self, timeout=END_S):
        """Stop it and wait until the rig is free. False if it would not go."""
        self._closing = True
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
        return True
