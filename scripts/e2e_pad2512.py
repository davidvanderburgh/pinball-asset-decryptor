"""PAD-2512: play every Stern SAM game file in a folder through the Emulate tab's player.

    python scripts/e2e_pad2512.py <folder of .bin files> <out_dir> [<how many at once>]

Each game runs in its own muted player process and its own settings folder: coins, Start
(pressed early on the two that check their mechanisms first), launch, both flippers, a few
playfield switches, a drain, the next ball, the service buttons, then quit.  Prints a line a
game and writes a sheet of its displays.
"""
import base64
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Run:
    def __init__(self, rom, folder):
        self.t0 = time.monotonic()
        self.p = subprocess.Popen([sys.executable, "-m", "pinball_decryptor", "--sam-play", rom, "--dir", folder,
                                   "--muted"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=FLAGS)
        self.coils, self.levels, self.said, self.frame, self.state, self.ready = [], [], [], None, {}, None
        self.frames = 0
        self.shots = []
        threading.Thread(target=self._read, daemon=True).start()

    def now(self):
        return time.monotonic() - self.t0

    def _read(self):
        for line in self.p.stdout:
            d = json.loads(line)
            t = d.pop("t")
            if t == "coil":
                self.coils.append((self.now(), d["n"]))
            elif t == "level":
                self.levels.append((d["game"], d["out"]))
            elif t == "frame":
                self.frame, self.frames = d, self.frames + 1
            elif t == "state":
                self.state = d
            elif t == "ready":
                self.ready = d
            else:
                self.said.append(d)

    def send(self, **d):
        self.p.stdin.write((json.dumps(d) + "\n").encode())
        self.p.stdin.flush()

    def tap(self, hold=0.05, after=0.35, **d):
        self.send(down=True, **d)
        time.sleep(hold)
        self.send(down=False, **d)
        time.sleep(after)

    def fired(self, n, since, wait=0.0):
        end = time.monotonic() + wait
        while True:
            hit = [t for t, c in list(self.coils) if c == n and t >= since]
            if hit or time.monotonic() >= end or self.p.poll() is not None:
                return hit[0] - since if hit else None
            time.sleep(0.05)

    def flips(self, n, coil, wait):
        """Which tap of a flipper button first fired its coil; None when none did."""
        end, taps = self.now() + wait, 0
        while self.now() < end:
            t, taps = self.now(), taps + 1
            self.tap(do="switch", n=n)
            if self.fired(coil, t, 0.5) is not None:
                return taps
        return None

    def shot(self, name):
        if self.frame:
            self.shots.append((name, dict(self.frame)))


def one(rom, out):
    name = os.path.basename(rom)
    r = Run(rom, tempfile.mkdtemp(prefix="pad2512-play-"))
    res = {"rom": name}
    try:
        while r.ready is None and r.p.poll() is None and r.now() < 20:
            time.sleep(0.05)
        if r.ready is None:
            raise RuntimeError("never ready: %s %s" % (r.said, r.p.stderr.read()[-300:]))
        res["title"] = r.ready["title"]
        time.sleep(12)
        r.shot("attract")
        for _ in range(4):
            r.tap(do="key", key="coin")
        t = r.now()
        r.tap(do="key", key="start")
        res["kick"] = r.fired(1, t, 65)
        time.sleep(1.5)
        res["lane"] = r.state["balls"]
        r.shot("ball 1")
        # Indiana Jones loads its Ark first, and has no flippers until that is done
        res["left"], res["right"] = r.flips(84, 15, 20), r.flips(82, 16, 3)
        r.send(do="launch")
        time.sleep(0.7)
        res["play"] = r.state["balls"]
        lane, trough = r.ready["lane"], r.ready["trough"]
        for n in range(24, 44):
            if n != lane and n not in trough:
                r.tap(do="switch", n=n, hold=0.06, after=0.1)
        r.shot("scored")
        # past the ball saver, then drain whatever is out until the game asks for the next ball
        time.sleep(16)
        t = r.now()
        for _ in range(6):
            r.send(do="drain")
            time.sleep(0.15)
        res["ball2"] = r.fired(1, t, 45)          # The Walking Dead counts its bonus for 30 s
        time.sleep(1.5)
        r.shot("ball 2")
        before = json.dumps(r.frame)
        r.tap(do="key", key="door", after=0.8)
        r.shot("door")
        r.tap(do="key", key="select", hold=0.2, after=1.2)
        r.tap(do="key", key="select", hold=0.2, after=1.2)
        r.shot("service")
        res["service"] = json.dumps(r.frame) != before
        r.tap(do="key", key="plus", hold=0.2, after=0.8)
        r.shot("plus")
        r.tap(do="key", key="back", hold=0.2, after=0.8)
        res["fps"] = round(r.frames / r.now(), 1)
        res["level"] = max(g for g, _o in r.levels), max(o for _g, o in r.levels)
        t = time.monotonic()
        r.send(do="quit")
        res["exit"] = r.p.wait(10), round(time.monotonic() - t, 1)
    except Exception as e:                                  # noqa: BLE001
        res["error"] = "%s: %s %s" % (type(e).__name__, e, r.said)
    finally:
        if r.p.poll() is None:
            r.p.kill()
    sheet(r.shots, os.path.join(out, os.path.splitext(name)[0] + ".png"))
    return res


def sheet(shots, path):
    from PIL import Image, ImageDraw
    if not shots:
        return
    im = Image.new("L", (3 * 262, 80 * ((len(shots) + 2) // 3)), 40)
    draw = ImageDraw.Draw(im)
    for i, (name, f) in enumerate(shots):
        dots = bytes(min(255, b * 17) for b in base64.b64decode(f["dots"]))
        x, y = (i % 3) * 262, (i // 3) * 80
        im.paste(Image.frombytes("L", (f["w"], f["h"]), dots).resize((256, 64), 0), (x, y + 14))
        draw.text((x + 2, y + 1), name, fill=220)
    im.save(path)


def main():
    folder, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    roms = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.lower().endswith((".bin", ".zip"))]
    bad = 0
    with cf.ThreadPoolExecutor(int(sys.argv[3]) if len(sys.argv) > 3 else 12) as ex:
        for res in ex.map(lambda p: one(p, out), roms):
            ok = not res.get("error") and res["kick"] is not None and res["left"] and res["right"] \
                and res["ball2"] is not None and res["level"][0] > 500 and res["level"][1] == 0 and res["exit"][0] == 0
            bad += not ok
            print("ok " if ok else "BAD", json.dumps(res), flush=True)
    print("DONE bad=%d of %d" % (bad, len(roms)), flush=True)


if __name__ == "__main__":
    main()
