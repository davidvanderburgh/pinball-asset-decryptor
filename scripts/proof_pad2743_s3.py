"""PAD-2743: the ball save blocks in a real game on the Spike 3 emulator, hidden and muted.

    python scripts/proof_pad2743_s3.py stage <out dir> <port key>        # Windows: the modes, compiled to C
    SLOT=n python3 scripts/proof_pad2743_s3.py run <out dir>/<key> <card>  # WSL, as root, with rig slot n held

saves0: 12 s, its light flashing for the last 4 s, 4 s of grace; begun with the ball in the shooter lane, then a drain.
saves1: one ball at most.  saves2: the player launches; stopped 5 s after a saved ball, its light flashing as at the
end.  results.txt has a line for each check: ok or BAD."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stage(out, key):
    sys.path.insert(0, W)
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    prof = MP.profiles()[re.sub(r"[-.]", "_", key) + "_spike3"]
    save = {"op": "ball_save", "flash_ms": 4000, "grace_ms": 4000, "launch": "auto", "again": "restart", "max_saves": 0, "insert": ""}
    said = {"hat": {"kind": "ball_saved", "when": "any"}, "do": [{"op": "log", "text": "HAT saved"}]}
    d = os.path.join(out, key)
    os.makedirs(d, exist_ok=True)
    for i, opts in enumerate(({"seconds": 12}, {"seconds": 60, "max_saves": 1}, {"seconds": 60, "launch": "manual"})):
        scripts = [{"hat": {"kind": "mode_start"}, "do": [dict(save, **opts)]}, said]
        if i == 2:
            scripts.append({"hat": {"kind": "every", "seconds": 25}, "do": [
                {"op": "if", "cond": {"k": "ball_save_on"}, "then": [{"op": "ball_save_stop"}], "else": None}]})
        prog = BM.normalize({"name": "SAVES%d" % i, "seconds": 0, "ends_on_drain": True, "game_modes": "stack", "scripts": scripts})
        bad = [x for x in BM.problems(prog, **BM.card_checks(prof)) if "save" in x.lower()]
        assert not bad, bad
        with open(os.path.join(d, "mode%d.c" % i), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(BM.to_c(prog, "saves%d" % i))
    shutil.copy(os.path.join(W, "tools", "spike2_emu", "modes", "sdk", "ports", "spike3", key + ".port"), os.path.join(d, "game.port"))
    print("staged", d)


def text(p):
    try:
        with open(p, "rb") as f:
            return f.read().decode("latin-1")
    except OSError:
        return ""


def run(d, card):
    T, n = os.path.join(W, "tools", "spike3_emu"), os.environ["SLOT"]
    out, name = os.path.join(d, "out"), os.path.basename(d)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    work = "/var/tmp/PAD-2743." + name
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work + "/files")
    t0 = time.time()

    def say(s):
        line = "%5d s %s" % (time.time() - t0, s)
        print(line, flush=True)
        with open(out + "/results.txt", "a") as f:
            f.write(line + "\n")

    def note(ok, what, s=""):
        say("%s %s: %s" % ("ok " if ok else "BAD", what, s))

    def sh(*a, **k):
        return subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, text=True, **k)
    r = sh("bash", W + "/tools/spike2_emu/modes/sdk/build_mode.sh", "-a", "a64", "-o", work + "/mode.so",
           *[os.path.join(d, "mode%d.c" % i) for i in range(3)])
    if r.returncode:
        sys.exit("compile: " + (r.stdout + r.stderr)[-600:])
    shutil.copy(d + "/game.port", work + "/files/game.port")
    sd = "/var/tmp/pad-s3/slot" + n
    log = sd + "/connectivity.up/dump/mode.log"
    for old in (log, sd + "/bridge.log", sd + "/switches.json", sd + "/nodesw", sd + "/balls.json", sd + "/speed"):
        if os.path.exists(old):
            os.remove(old)                               # the slot's last run's
    env = dict(os.environ, PAD_LABEL="PAD-2743", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_S3_MODE_SO=work + "/mode.so",
               PAD_S3_MODE_FILES=work + "/files")
    game = subprocess.Popen(["bash", T + "/s3run.sh", card, "--slot", n, "--fresh", "--bus", "--bridge", "--secs", "700"],
                            env=env, stdin=subprocess.DEVNULL, stdout=open(out + "/run.log", "w"), stderr=subprocess.STDOUT)

    def press(*a):
        return sh("python3", T + "/s3press.py", a[0], n, *[str(x) for x in a[1:]])

    def wait(cond, secs, step=0.25):
        end = time.time() + secs
        while time.time() < end and game.poll() is None:
            if cond():
                return True
            time.sleep(step)
        return bool(cond())

    def bridge():
        return text(sd + "/bridge.log")

    def waits():                                         # a ball in the shooter lane
        t = bridge()
        return t.rfind("the ball reaches the shooter lane") > t.rfind("launched into play")

    def launch():
        for _ in range(6):
            press("sw", "ACTION BUTTON", 200)
            press("plunge")
            if wait(lambda: not waits(), 3):
                return True
        return False

    def ask(i):
        for pid in filter(str.isdigit, os.listdir("/proc")):       # its request file, in the game's own view of /dump
            try:
                if os.readlink("/proc/%s/root" % pid).startswith(sd + "/root") and text("/proc/%s/comm" % pid).strip() == "game":
                    open("/proc/%s/root/connectivity/dump/saves%d.start" % (pid, i), "w").close()
                    return
            except OSError:
                continue
        say("no game process to ask")

    def drained_out(m):
        """The ball drains till the game's own save lets it go and the ball ends."""
        for _ in range(8):
            if waits():
                launch()
                time.sleep(4)
            press("drain")
            if wait(lambda: "ball ended" in text(log)[m:] or "END" in text(log)[m:], 6):
                return True
        return False

    def since(m, pat, secs):
        ok = wait(lambda: re.search(pat, text(log)[m:]), secs)
        note(ok, pat, "" if ok else "not in: " + " | ".join(re.findall(r"ball save: .*", text(log)[m:])[-3:]))
        return ok
    try:
        if not wait(lambda: "gate is in" in text(log), 300, 1):
            sys.exit("no game: " + text(out + "/run.log")[-400:])
        say("game up")
        time.sleep(8)
        for _ in range(12):
            press("gamesetup") if "elg" in name else None          # its first boot's GAME SETUP screen
            press("coin", 4)
            press("sw", "START BUTTON", 200)
            if wait(lambda: "in_game 0 -> 1" in text(log), 5):
                break
        note(wait(waits, 20), "a game, its ball in the shooter lane")
        for i in range(2):                                          # more players: enough balls
            press("sw", "START BUTTON", 200)
            time.sleep(1)
        # a save begun with the ball in the lane: it stays there, its time runs once it is out
        m = len(text(log))
        ask(0)
        since(m, r"ball save: 12 s", 10)
        time.sleep(4)
        note(waits() and "HAT saved" not in text(log)[m:], "the ball in the lane is left there")
        note(launch(), "launched")
        since(m, r"the ball is out - its time runs", 6)
        time.sleep(2)
        press("drain")
        since(m, r"HAT saved", 10)
        note(wait(lambda: not waits(), 12), "launched for the player")
        since(m, r"the light blinks", 20)
        since(m, r"the light is out", 8)
        since(m, r"over \(its time is up\), 1 ball", 8)
        drained_out(m)
        since(m, r"SAVES0\] END", 5)
        for i in (1, 2):
            wait(waits, 25)
            m = len(text(log))
            ask(i)
            since(m, r"ball save: 60 s", 10)
            launch()
            since(m, r"the ball is out - its time runs", 6)
            time.sleep(2)
            press("drain")
            since(m, r"HAT saved", 10)
            if i == 1:
                since(m, r"over \(it saved all it was to\), 1 ball", 5)
            else:
                time.sleep(5)
                note(waits(), "the saved ball waits for the player")
                launch()
                since(m, r"stopped - its last", 30)
                since(m, r"the light blinks", 5)
                since(m, r"over \(its time is up\)", 12)
            drained_out(m)
            since(m, r"SAVES%d\] END" % i, 5)
        note(game.poll() is None, "the game still runs")
    finally:
        for a, b in ((log, "mode.log"), (sd + "/bridge.log", "bridge.log")):
            if os.path.exists(a):
                shutil.copy(a, os.path.join(out, b))
        with open(out + "/switches.json", "w") as f:
            json.dump(json.loads(text(sd + "/switches.json") or "{}"), f)
        game.terminate()
        try:
            game.wait(25)
        except subprocess.TimeoutExpired:
            game.kill()
        sh("bash", T + "/s3slot.sh", "trim", n)
        shutil.rmtree(work, ignore_errors=True)
        told = text(out + "/results.txt")
        say("FINISHED, %d bad" % told.count("BAD") if re.search(r"(?m)^ *\d+ s (ok|BAD) ", told) else "FINISHED: no game ran")


if __name__ == "__main__":
    stage(*sys.argv[2:4]) if sys.argv[1] == "stage" else run(*sys.argv[2:4])
