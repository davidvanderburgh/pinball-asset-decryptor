"""PAD-2392: proof of watching a Blocks mode on a maker's emulator, through the helper the Modes tab starts.

:func:`drive` is the same for every maker: one shot starts the mode below, and it counts once a
second, so its blocks, its variable and its timer can be checked with nobody at the switches.

    python scripts/proof_pad2392.py pinheck <port label> <stock update> <out folder> [frozen seconds]
    python scripts/proof_pad2392.py spike3 <port label> <unpacked card, in WSL> <out folder> <slot> <shot> [frozen seconds]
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


PROGRAM = {"format": 1, "seconds": 0, "vars": [{"name": "count", "reset": "mode"}, {"name": "big", "reset": "mode"}],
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
        self.heard = []                     # (when, block, its count) of every block that ran
        self.ended = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            now = time.monotonic()
            self.live = self.live or bool(d.get("live") or d.get("hits"))    # Stern's helpers say no "live"
            if "paused" in d:
                self.paused = d["paused"]
            for k in ("vars", "timers", "held", "on"):
                if k in d:
                    setattr(self, k, d[k])
            for b, n in (d.get("hits") or {}).items():
                self.hits[int(b)] = n
                self.heard.append((now, int(b), n))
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
    time.sleep(12.2)
    at = [(t, k) for t, b, k in h.heard[n:] if b == COUNT]
    gaps = sorted(b[0] - a[0] for a, b in zip(at, at[1:]))
    # An emulated game on a busy PC skips a beat now and then, so one long gap says nothing about the strip:
    # each run told on its own (never two at once) means it was told before the next one.
    check("each run of the once-a-second block is told on its own, a second apart", len(gaps) >= 5 and
          all(b[1] - a[1] == 1 for a, b in zip(at, at[1:])) and 0.8 < gaps[len(gaps) // 2] < 1.5,
          ["%.2f" % g for g in gaps])
    check("variables", h.until(lambda: h.vars and h.vars[0] == h.hits[COUNT] and h.vars[1] == -7, 0.6) is not None, h.vars)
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
    check("and leaves the game running", ok and h.until(lambda: h.hits[COUNT] >= n + 2, 8) is not None and not h.paused,
          "live %s, on %s, paused %s, runs %s -> %s" % (h.live, getattr(h, "on", None), h.paused, n, h.hits.get(COUNT)))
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


def spike3(label, card, out, slot, shot, frozen_s):
    """A watched 64-bit build played in a real game on Spike 3 rig *slot* (Ubuntu, hidden and muted, a player's game
    started by the rig's own play.sh)."""
    import shutil
    from pinball_decryptor.plugins.stern import block_modes as BM, block_watch as SBW
    distro = os.environ.get("PAD_S3_DISTRO", "Ubuntu")

    def lin(p):
        p = os.path.abspath(p).replace("\\", "/")
        return "/mnt/%s%s" % (p[0].lower(), p[2:]) if p[1:2] == ":" else p

    def wsl(*args):
        return ["wsl.exe", "-d", distro, "-u", "root", "--", *args] if sys.platform == "win32" else list(args)
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    out = os.path.abspath(out)
    shutil.rmtree(out, ignore_errors=True)
    project, sdk = os.path.join(out, "proj"), os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
    mine = os.path.join(project, "modes", "watch_proof", "watch_proof.c")
    write_mode(os.path.dirname(mine), shot)
    stock = BM.blocks_path(project, "watch_proof")
    if not os.path.isfile(stock):
        os.replace(os.path.join(os.path.dirname(mine), "watch_proof.blocks.json"), stock)
    open(mine, "w").close()
    sources, modes = SBW.watched_sources(project, [("watch_proof", mine)], out)
    if list(modes) != ["watch_proof"]:
        raise SystemExit("the proof's mode is not watched: %r" % modes)
    so = os.path.join(out, "mode.so")
    subprocess.run(wsl("bash", lin(os.path.join(sdk, "build_mode.sh")), "-a", "a64", "-o", lin(so),
                       *[lin(s) for s in sources], lin(os.path.join(sdk, "mode_file.c"))), check=True, env=env)
    files = os.path.join(out, "files")
    os.makedirs(files)
    shutil.copyfile(os.path.join(sdk, "ports", "spike3", label + ".port"), os.path.join(files, "game.port"))
    script = os.path.join(out, "run.sh")
    with open(script, "w", encoding="utf-8", newline="\n") as f:
        f.write(RUN_S3.format(root=lin(ROOT), out=lin(out), card=card, slot=slot, shot=shot.upper()))
    key = modes["watch_proof"].get("key") or "watch_proof"
    game = subprocess.Popen(wsl("bash", lin(script)), env=env, stdin=subprocess.DEVNULL)
    try:
        return drive(wsl("bash", lin(os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh")), "--watch", str(slot)),
                     key, frozen_s, 420.0)
    finally:
        subprocess.run(wsl("bash", lin(os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh")), "--stop", str(slot)), env=env)
        try:
            game.wait(60)
        except subprocess.TimeoutExpired:
            game.kill()


RUN_S3 = """#!/bin/bash
E={root}/tools/spike3_emu; O={out}; S={slot}
W=/var/tmp/pad2392_s3/$S; rm -rf "$W"; mkdir -p "$W"; cp -r "$O/files" "$O/mode.so" "$W/"
( PLUNGE=0 PROOF=game HOLD=1 bash "$E/proofs/play.sh" "$S" > "$O/play.out" 2>&1
  for i in 1 2 3 4 5 6; do python3 "$E/s3press.py" sw "$S" "{shot}" 200; sleep 2; done ) >> "$O/press.out" 2>&1 &
env PAD_LABEL=PAD-2392 PAD_HIDDEN=1 PAD_S3_MODE_SO="$W/mode.so" PAD_S3_MODE_FILES="$W/files" \\
    bash "$E/s3run.sh" "{card}" --slot "$S" --fresh --window --secs 1000 > "$O/run.out" 2>&1
"""


def main():
    if sys.argv[1:2] == ["spike3"]:
        a = sys.argv[2:]
        got = spike3(*a[:5], float(a[5]) if len(a) > 5 else 60.0)
        print("%d of %d" % (sum(ok for _w, ok, _s in got), len(got)))
        return 0 if all(ok for _w, ok, _s in got) else 1
    kind, label, stock, out = sys.argv[1:5]
    out = os.path.abspath(out)
    os.makedirs(out, exist_ok=True)
    frozen_s = float(sys.argv[5]) if len(sys.argv) > 5 else 10.0
    got = {"pinheck": pinheck}[kind](label, stock, out, frozen_s)
    return 0 if got and all(ok for _w, ok, _s in got) and len(got) >= 11 else 1


if __name__ == "__main__":
    sys.exit(main())
