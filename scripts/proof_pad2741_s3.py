"""PAD-2741: the slingshot power blocks in a real game on the Spike 3 emulator, hidden and muted.

    python scripts/proof_pad2741_s3.py stage <out dir>                   # Windows: the modes, compiled to C, per port
    python3 scripts/proof_pad2741_s3.py compile <out dir>/<port>         # WSL: its mode.so (else `run` makes it)
    python3 scripts/proof_pad2741_s3.py run <out dir>/<port> <card>      # WSL, as root: one build

Three modes made of the blocks: slings0 (all to 150 %, the first alone to 25 % with 10 s left, all back to normal with 5 s
left), slings1 (all to 150 % and the mode ends), slings2 (all to 50 %, ended by a drain, then by a tilt). What each slingshot is
set to is read off the rules the game sends its node boards (cmd 41, s3bridge's `[rule]` lines), with the boards' clock at
1000 ticks a second (PAD_S3_TICKS) so a tick is a millisecond. results.txt has a line for each check: ok or BAD."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stage(out):
    sys.path.insert(0, W)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    ports = os.path.join(W, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3")
    P = MP.profiles()
    for f in sorted(os.listdir(ports)):
        key = f[:-5]
        prof = P[re.sub(r"[-.]", "_", key) + "_spike3"]

        def slings(which, v):
            return {"op": "sling_power", "which": which, "to": "set", "percent": {"k": "num", "v": v}}

        def left(s, *do):
            return {"hat": {"kind": "seconds_left", "seconds": s}, "do": list(do)}

        def start(*do):
            return {"hat": {"kind": "mode_start"}, "do": list(do)}
        d = os.path.join(out, key)
        os.makedirs(d, exist_ok=True)
        for i, (secs, scripts) in enumerate((
                (15, [start(slings("all", 150)), left(10, slings(prof.slingshots[0], 25)),
                      left(5, {"op": "sling_power", "which": "all", "to": "normal"})]),
                (6, [start(slings("all", 150))]), (60, [start(slings("all", 50))]))):
            prog = BM.normalize({"name": "SLINGS%d" % i, "seconds": secs, "scripts": scripts,
                                 "game_modes": "stack" if i == 2 else "block"})
            bad = [x for x in BM.problems(prog, **BM.card_checks(prof)) if "slingshot" in x]
            assert not bad, bad
            with open(os.path.join(d, "mode%d.c" % i), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(BM.to_c(prog, "slings%d" % i))
        shutil.copy(os.path.join(ports, f), os.path.join(d, "game.port"))
        print(key, prof.slingshots)


def compile_modes(d):
    r = subprocess.run(["bash", W + "/tools/spike2_emu/modes/sdk/build_mode.sh", "-a", "a64", "-o", d + "/mode.so",
                        *[os.path.join(d, "mode%d.c" % i) for i in range(3)]], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode:
        sys.exit("compile: " + (r.stdout + r.stderr)[-600:])


def run(d, card):
    T = os.path.join(W, "tools", "spike3_emu")
    out, name = os.path.join(d, "out"), os.path.basename(d)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    work = "/var/tmp/PAD-2741." + name
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work + "/files")
    t0, bad = time.time(), [0]

    def say(s):
        line = "%5d s %s" % (time.time() - t0, s)
        print(line, flush=True)
        with open(out + "/timeline.txt", "a") as f:
            f.write(line + "\n")

    def note(ok, what, s):
        bad[0] += not ok
        say("%s %s: %s" % ("ok" if ok else "BAD", what, s))
        with open(out + "/results.txt", "a") as f:
            f.write("%s %s: %s\n" % ("ok" if ok else "BAD", what, s))

    def sh(*a, **k):
        return subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, text=True, **k)

    def text(p):
        try:
            with open(p, "rb") as f:
                return f.read().decode("latin-1")
        except OSError:
            return ""

    if not os.path.exists(d + "/mode.so"):
        compile_modes(d)
    shutil.copy(d + "/mode.so", work + "/mode.so")
    shutil.copy(d + "/game.port", work + "/files/game.port")
    n = os.environ.get("SLOT") or sh("bash", T + "/s3slot.sh", "free").stdout.strip()
    sd = "/var/tmp/pad-s3/slot" + n
    log = sd + "/connectivity.up/dump/mode.log"
    for old in (log, sd + "/bridge.log", sd + "/switches.json", sd + "/nodesw", sd + "/balls.json", sd + "/speed"):
        if os.path.exists(old):
            os.remove(old)                               # the slot's last run's
    env = dict(os.environ, PAD_LABEL="PAD-2741", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_S3_TICKS="1000",
               PAD_S3_MODE_SO=work + "/mode.so", PAD_S3_MODE_FILES=work + "/files")
    game = subprocess.Popen(["bash", T + "/s3run.sh", card, "--slot", n, "--fresh", "--bus", "--bridge", "--secs", "600"],
                            env=env, stdin=subprocess.DEVNULL, stdout=open(out + "/run.log", "w"), stderr=subprocess.STDOUT)
    say("slot " + n)

    def press(*a):
        return sh("python3", T + "/s3press.py", a[0], n, *[str(x) for x in a[1:]])

    def wait(cond, secs, step=0.25):
        end = time.time() + secs
        while time.time() < end and game.poll() is None:
            if cond():
                return True
            time.sleep(step)
        return bool(cond())

    def found(t):
        return [(int(m[1]), int(m[2]), int(m[3]), int(m[4]), m[5] and int(m[5])) for m in re.finditer(
            r"node (\d+) coil (\d+) armed: pulse (\d+)/255 (\d+) ms(?:, hold \d+/255)?(?:, fired by input (\d+))?", t)]

    def rules(since=0):
        """[(node, coil, power, ms, the switch that fires it)] the game sent, in order."""
        return found(text(sd + "/bridge.log")[since:])

    def in_play():
        t = text(sd + "/bridge.log")
        return t.rfind("launched into play") > max(t.rfind("the ball reaches the shooter lane"), t.rfind("drain"))

    def play(secs):
        """The ball rolls over playfield switches for so long: a ball save runs out only on a ball in play.
        A shot can start a mode of the game's own, so slings2 runs beside those."""
        sws = [k for (nb, _b), k in sorted(table.items()) if nb > 7 and re.search("SLING|RETURN|INLANE|IN LANE|POP BUMPER|SPINNER|ORBIT|TARGET", k, re.I)
               and not re.search("SHOOTER|OUTLANE|OUT LANE", k, re.I)][:14] or ["LEFT SLINGSHOT"]
        end, i = time.time() + secs, 0
        while time.time() < end:
            press("sw", sws[i % len(sws)], 100)
            time.sleep(0.9)
            i += 1

    def launch():
        """The ball in the lane goes into play, when there is one."""
        for _ in range(6):
            press("sw", "ACTION BUTTON", 200)
            press("plunge")
            if wait(in_play, 3):
                return True
        return False

    def now():
        """The rules the boards hold: {(node, coil): (power, ms, switch)}; one the game has cleared is not there."""
        out = {}
        for ln in text(sd + "/bridge.log").splitlines():
            m = re.search(r"node (\d+) coil (\d+): rule cleared$", ln)
            if m:
                out.pop((int(m[1]), int(m[2])), None)
            elif " armed: pulse" in ln:
                for a, b, p, ms, sw in found(ln):
                    out[(a, b)] = (p, ms, sw)
        return out

    def ask(i):
        for pid in filter(str.isdigit, os.listdir("/proc")):       # its request file, in the game's own view of /dump
            try:
                if os.readlink("/proc/%s/root" % pid).startswith(sd + "/root") and text("/proc/%s/comm" % pid).strip() == "game":
                    open("/proc/%s/root/connectivity/dump/slings%d.start" % (pid, i), "w").close()
                    return
            except OSError:
                continue
        say("no game process to ask")

    try:
        if not wait(lambda: "gate is in" in text(log), 300, 1):
            sys.exit("no game: " + text(out + "/run.log")[-400:])
        say("game up")
        table = {}

        def slings():
            rows = json.loads(text(sd + "/switches.json") or "{}")
            for k, v in (rows.items() if isinstance(rows, dict) else [(x[0], x[1:]) for x in rows]):
                table[(v[0], v[1])] = k
            return {k: v for k, v in now().items() if re.search(r"SLING", table.get((k[0], v[2]), ""), re.I)}
        time.sleep(8)
        for _ in range(12):
            press("gamesetup") if "elg" in name else None          # its first boot's GAME SETUP screen
            press("coin", 4)
            press("sw", "START BUTTON", 200)
            wait(slings, 3)
            press("sw", "ACTION BUTTON", 200)
            if wait(slings, 6):
                break
        if not slings():
            shot = sorted((f for f in os.listdir(sd + "/frames") if f.endswith(".png")), key=lambda f: int(re.sub(r"\D", "", f)))
            for f in shot[-2:]:
                shutil.copy(sd + "/frames/" + f, out)
            sys.exit("no game started: rules %s, coins and Start seen: %s" % (now(), text(log)[-300:]))
        note(launch(), "the ball", "in play")
        time.sleep(2)
        stock = now()
        P = slings()
        words = {k: table[(k[0], v[2])] for k, v in P.items()}
        say("slings: %s" % ", ".join("%s node %d coil %d %d/255 %d ms" % (words[k], *k, *P[k][:2]) for k in sorted(P)))
        names = re.search(r"^text slingshots\s+(.*)$", text(d + "/game.port"), re.M)[1].split(",")
        rows = int(re.search(r"^value sling_rows\s+(\d+)", text(d + "/game.port"), re.M)[1])
        note(len(P) == len(names) and all(v[1] for v in P.values()), "the game's own", "%d slings, %s ms" % (len(P), sorted({v[1] for v in P.values()})))

        def ms():
            return {words[k]: now().get(k, (0, 0))[1] for k in P}

        def at(k, pct):                                  # that share of the game's own time, 8 to 64 ms as the runtime keeps it
            return min(max(64, P[k][1]), max(8, (P[k][1] * pct + 50) // 100))

        def is_all(pct):
            return lambda: all(ms()[words[k]] == at(k, pct) for k in P)

        def one():
            low = [k for k in P if ms()[words[k]] == at(k, 25)]
            return len(low) == 1 and all(ms()[words[k]] == at(k, 150) for k in P if k not in low)

        def others():
            return {k: v for k, v in now().items() if k not in P and v[2] is not None}
        rest = {k: v for k, v in stock.items() if k not in P and v[2] is not None}

        mark = len(text(sd + "/bridge.log"))
        ask(0)
        note(wait(is_all(150), 4), "all to 150 %", str(ms()))
        time.sleep(2)
        sent = [x for x in rules(mark) if x[:2] in P]
        full = all(at(k, 150) == P[k][1] for k in P)     # AC/DC Remastered ships at the top of Stern's own setting
        note(len(re.findall(r"stays at \d+ ms \(150% asked", text(log))) >= rows if full else len(sent) == rows,
             "already at the top, and the log says so" if full else "sent once each", "%d rules for %d slings" % (len(sent), rows))
        note(wait(one, 6), "one to 25 %", str(ms()))
        note(wait(is_all(100), 7), "back to normal", str(ms()))
        note(all(now().get(k, (0, 0))[0] == P[k][0] for k in P), "the power", "as the game had it")
        note(others() == rest, "the other ruled coils", "%d unchanged" % len(rest) if others() == rest else "%s -> %s" % (rest, others()))
        wait(lambda: "[SLINGS0] END" in text(log), 8)
        ask(1)
        up = wait(is_all(150), 4)
        note(up and wait(is_all(100), 9), "the mode's end", str(ms()))
        time.sleep(1)
        # Transformers serves every drained ball back on the rig, with no mode running too (PAD-2204, its port's head)
        saved = name.startswith("transformers")
        if saved:
            say("not checked: the ball's end (this game never ends a ball by a drain on the rig)")
        for how in ("a tilt",) if saved else ("the ball's end", "a tilt"):
            if how != "a tilt":
                play(14)
            ask(2)
            up = wait(is_all(50), 4)
            note(up, "all to 50 %", str(ms()))
            m = len(text(log))
            if how == "a tilt":
                tilt = next((k for k in table.values() if re.search("tilt pendulum|^tilt$", k, re.I)), "TILT")
                for _ in range(4):
                    press("sw", tilt, 150)
                    time.sleep(1.2)
            else:
                for _ in range(8):                       # the ball save may serve it again
                    press("drain")
                    if wait(lambda: "the ball ended" in text(log)[m:], 4):
                        break
                    launch()
                    play(16)
                    if "[SLINGS2] END" in text(log)[m:]:   # its own minute ran out first: once more on this ball
                        m = len(text(log))
                        ask(2)
                        up = wait(is_all(50), 4)
            back = wait(lambda: re.search(r"back to \d+ ms", text(log)[m:]), 20)
            said = "; ".join(re.findall(r"slings: .*", text(log)[m:]))[:160]
            if how == "a tilt":
                press("drain")                           # the dead ball comes home, then the next one is served
            for _ in range(8):                           # the rules the game sends for the next ball (or game)
                if wait(is_all(100), 6):
                    break
                press("coin", 2)
                press("sw", "START BUTTON", 200)
                press("sw", "ACTION BUTTON", 200)
            back = back and (how == "a tilt" or "the ball ended" in said)
            note(up and back and is_all(100)(), how, "%s | %s" % (ms(), said))
            launch()
            time.sleep(1)
        note(game.poll() is None, "alive", "the game still runs")
    finally:
        for f in sorted((f for f in os.listdir(sd + "/frames") if f.endswith(".png")), key=lambda f: int(re.sub(r"\D", "", f)))[-2:] \
                if bad[0] and os.path.isdir(sd + "/frames") else ():
            shutil.copy(sd + "/frames/" + f, out)
        for a, b in ((log, "mode.log"), (sd + "/switches.json", "switches.json"), (sd + "/bridge.log", "bridge.log")):
            if os.path.exists(a):
                shutil.copy(a, out + "/" + b)
        game.terminate()
        try:
            game.wait(20)
        except subprocess.TimeoutExpired:
            game.kill()
        sh("bash", T + "/s3slot.sh", "trim", n)
        shutil.rmtree(work, ignore_errors=True)
        done = len(re.findall("^ok", text(out + "/results.txt"), re.M))
        say("S3DONE %s %s" % (name, "PASS" if not bad[0] and done == (12 if name.startswith("transformers") else 14) else "BAD (%d ok, %d bad)" % (done, bad[0])))


if __name__ == "__main__":
    if sys.argv[1] == "stage":
        stage(sys.argv[2])
    elif sys.argv[1] == "compile":
        compile_modes(os.path.abspath(sys.argv[2]))
    else:
        run(os.path.abspath(sys.argv[2]), sys.argv[3])
