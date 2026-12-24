"""PAD-2392: proof of watching a Blocks mode on a maker's emulator, through the helper the Modes tab starts.

:func:`drive` is the same for every maker: one shot starts the mode below, and it counts once a
second, so its blocks, its variable and its timer can be checked with nobody at the switches.

    python scripts/proof_pad2392.py pinheck <port label> <stock update> <out folder> [frozen seconds]
"""
import json
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pinball_decryptor.core import block_watch as BW                                          # noqa: E402


def num(v):
    return {"k": "num", "v": v}


PROGRAM = {"format": 1, "vars": [{"name": "count", "reset": "mode"}, {"name": "big", "reset": "mode"}],
           "timers": [{"name": "fuse"}], "scripts": [
    {"hat": {"kind": "shot", "shot": "SHOT", "when": "idle"}, "do": [{"op": "start_mode"}]},            # 0, 1
    {"hat": {"kind": "mode_start"}, "do": [                                                          # 2
        {"op": "set", "var": "big", "value": num(-7)},                                               # 3
        {"op": "timer_start", "timer": "fuse", "ms": num(600000)}]},                                 # 4
    {"hat": {"kind": "every", "seconds": 1, "when": "running"}, "do": [                                # 5
        {"op": "change", "var": "count", "by": num(1)},                                              # 6
        {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "count"}, "b": num(3)},     # 7
         "then": [{"op": "score", "points": num(1000)}],                                             # 8
         "else": [{"op": "log", "text": "warming up"}]}]}]}                                          # 9
MODE = "name = Watch proof\ntitle = WATCH PROOF\nseconds = 0\npoints = 0\n"
COUNT, IF, SCORE = 6, 7, 8


def write_mode(folder, shot, text=MODE, name="watch_proof"):
    """The mode in *folder*, started by *shot*."""
    prog = json.loads(json.dumps(PROGRAM).replace("SHOT", shot))
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    with open(os.path.join(folder, name + ".blocks.json"), "w", encoding="utf-8") as f:
        json.dump(prog, f)


class Helper:
    """The helper, read the way the app reads it: every change with the moment it was heard."""

    def __init__(self, cmd):
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = cmd() if callable(cmd) else subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, creationflags=flags)
        self.hits, self.vars, self.timers = {}, [], []
        self.live = self.paused = self.on = False
        self.held = None
        self.heard = []                     # (when, block) of every block that ran
        self.ended = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            now = time.monotonic()
            self.live = self.live or bool(d.get("live"))
            if "paused" in d:
                self.paused = d["paused"]
            for k in ("vars", "timers", "held", "on"):
                if k in d:
                    setattr(self, k, d[k])
            for b, n in (d.get("hits") or {}).items():
                self.hits[int(b)] = n
                self.heard.append((now, int(b)))
        self.ended = True

    def ask(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def until(self, what, seconds):
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            if what():
                return time.monotonic() - t0
            time.sleep(0.01)
        return None

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass


def drive(cmd, key, frozen_s=10.0, up_s=240.0):
    """-> [(what, passed, what was seen)]"""
    out = []

    def check(what, ok, seen=""):
        out.append((what, bool(ok), str(seen)))
        print("%s  %s  %s" % ("PASS" if ok else "FAIL", what, seen), flush=True)
        return ok

    h = Helper(cmd)
    if not check("the run is found and watched", h.until(lambda: h.live, up_s) is not None):
        return out
    if not check("the mode starts and its blocks light up", h.until(lambda: h.hits.get(SCORE, 0) >= 2, up_s) is not None,
                 h.hits):
        return out
    n = len(h.heard)
    time.sleep(6.2)
    at = [t for t, b in h.heard[n:] if b == COUNT]
    gaps = [b - a for a, b in zip(at, at[1:])]
    # a game slower than real time has longer seconds; what counts is that each run is told as it comes
    check("the once-a-second block is told within 0.5 s of each run", len(gaps) >= 3 and
          max(gaps) - min(gaps) < 0.5 and min(gaps) > 0.5, ["%.2f" % g for g in gaps])
    check("variables", h.vars and h.vars[0] == h.hits[COUNT] and h.vars[1] == -7, h.vars)
    check("mode running", h.on)

    h.ask("pause")
    took = h.until(lambda: h.paused, 5)
    check("Pause freezes the game", took is not None, "after %.2f s" % (took or -1))
    time.sleep(0.4)
    was, timer = dict(h.hits), h.timers[0]
    time.sleep(frozen_s)
    check("nothing runs while it is paused", h.hits == was and h.paused, "for %.0f s" % frozen_s)
    t0 = time.monotonic()
    h.ask("resume")
    h.until(lambda: h.hits[COUNT] >= was[COUNT] + 2, 8)
    ran = time.monotonic() - t0
    check("Resume: it goes on, its timer where it was", h.hits[COUNT] >= was[COUNT] + 2 and
          timer - h.timers[0] < (ran + 2.5) * 1000, "timer %d -> %d ms, %.1f s later" % (timer, h.timers[0], ran))

    seen = []
    for _ in range(4):
        before = h.held
        h.ask("step %s" % key)
        h.until(lambda: h.held is None, 2) if before is not None else None
        ok = h.until(lambda: h.held is not None and h.paused, 6)
        seen.append((h.held, list(h.vars)))
        if ok is None:
            break
        time.sleep(0.5 if len(seen) != 2 else 3)              # longer than a block waits by itself
        if h.held != seen[-1][0]:
            seen.append("it went on by itself")
    order = [x[0] for x in seen]
    ring = [5, COUNT, IF, SCORE]
    check("Step goes block by block", len(order) == 4 and
          all(b == ring[(ring.index(a) + 1) % 4] for a, b in zip(order, order[1:]) if a in ring) and order[0] in ring, seen)
    h.ask("resume")
    n = h.hits[COUNT]
    check("Resume after Step", h.until(lambda: h.hits[COUNT] >= n + 2 and not h.paused, 8) is not None)

    h.ask("pause")
    h.until(lambda: h.paused, 5)
    h.close()
    check("closing the app ends the helper", h.until(lambda: h.ended, 10) is not None)
    h = Helper(cmd)
    ok = h.until(lambda: h.live and h.hits.get(COUNT), 10) is not None
    n = h.hits.get(COUNT, 0)
    check("and leaves the game running", ok and h.until(lambda: h.hits[COUNT] >= n + 2, 8) is not None and not h.paused)
    h.close()
    return out


def pinheck(label, stock, out, frozen_s):
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    from pinball_decryptor.webui.modes_blockwatch import SocketHelper
    os.environ["PAD_SPOOKY_MODES_DIR"] = os.path.join(out, "modes")
    write_mode(SM.title_dir(label, seed=False), "switch_20")
    watch = BW.Watched()
    prg = SM.stage_try(label, os.path.join(out, "try"), stock, watch=watch)
    key = next(iter(watch.modes))
    game = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "pinheck_emu", "window.py"), stock, "--prg", prg,
                             "--mute", "--headless", str(int(75 + frozen_s)), "--script",
                             "coin@14,start@15,%s,20@28,20@31,20@34" %
                             ("launch@24:1.2" if label.startswith("jetsons") else "plunge@20")],
                            stdout=open(os.path.join(out, "window.log"), "w"), stderr=subprocess.STDOUT)
    try:
        return drive(lambda: SocketHelper(prg + ".watch.port", watch.run), key, frozen_s)
    finally:
        game.kill()


def main():
    kind, label, stock, out = sys.argv[1:5]
    out = os.path.abspath(out)
    os.makedirs(out, exist_ok=True)
    frozen_s = float(sys.argv[5]) if len(sys.argv) > 5 else 10.0
    got = {"pinheck": pinheck}[kind](label, stock, out, frozen_s)
    return 0 if got and all(ok for _w, ok, _s in got) and len(got) >= 11 else 1


if __name__ == "__main__":
    sys.exit(main())
