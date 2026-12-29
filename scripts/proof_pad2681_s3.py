"""PAD-2681 on the Spike 3 emulator: the drop target blocks in a real game, hidden and muted. As root in WSL.

    python3 scripts/proof_pad2681_s3.py <folder proof_pad2681_stage.py --spike3 made for one build> <card>

Coil fires are the 0x40 frames of the node bus (PAD_S3_NBTRACE). For each bank: a reset with no target down, then with
each target's switch held closed in turn until a coil answers; a knock-down with the targets up. results.txt has a line
for each: ok or BAD."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

D, CARD = os.path.abspath(sys.argv[1]), sys.argv[2]
W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = os.path.join(W, "tools", "spike3_emu")
OUT = os.path.join(D, "out")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
WORK = "/var/tmp/PAD-2681.s3." + os.path.basename(D)
shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(WORK + "/files")
T0 = time.time()
bad = 0


def say(s):
    line = "%5d s %s" % (time.time() - T0, s)
    print(line, flush=True)
    with open(OUT + "/timeline.txt", "a") as f:
        f.write(line + "\n")


def note(ok, what, s):
    global bad
    bad += not ok
    say("%s %s: %s" % ("ok" if ok else "BAD", what, s))
    with open(OUT + "/results.txt", "a") as f:
        f.write("%s %s: %s\n" % ("ok" if ok else "BAD", what, s))


def sh(*a, **k):
    return subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, text=True, **k)


modes = sorted((f for f in os.listdir(D) if re.match(r"mode\d+\.c$", f)), key=lambda f: int(f[4:-2]))
r = sh("bash", W + "/tools/spike2_emu/modes/sdk/build_mode.sh", "-a", "a64", "-o", WORK + "/mode.so", *[os.path.join(D, m) for m in modes])
if r.returncode:
    sys.exit("compile: " + (r.stdout + r.stderr)[-600:])
shutil.copy(D + "/game.port", WORK + "/files/game.port")
if sh("python3", T + "/s3store.py", "path", CARD).returncode:
    say("putting the card in the store")
    r = sh("python3", T + "/s3store.py", "build", CARD)
    if r.returncode:
        sys.exit("store: " + (r.stdout + r.stderr)[-600:])
N = sh("bash", T + "/s3slot.sh", "free").stdout.strip()
SD = "/var/tmp/pad-s3/slot" + N
X = SD + "/connectivity.up/dump"
for old in (X + "/mode.log", SD + "/nbtrace.log", SD + "/switches.json"):      # the slot's last run's
    if os.path.exists(old):
        os.remove(old)
env = dict(os.environ, PAD_LABEL="PAD-2681", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_S3_NBTRACE="1",
           PAD_S3_MODE_SO=WORK + "/mode.so", PAD_S3_MODE_FILES=WORK + "/files")
run = subprocess.Popen(["bash", T + "/s3run.sh", CARD, "--slot", N, "--fresh", "--bus", "--bridge", "--secs", "1100"],
                       env=env, stdin=subprocess.DEVNULL, stdout=open(OUT + "/run.log", "w"), stderr=subprocess.STDOUT)
say("slot " + N)


def text(p):
    try:
        with open(p, "rb") as f:
            return f.read().decode("latin-1")
    except OSError:
        return ""


def press(*a):
    return sh("python3", T + "/s3press.py", a[0], N, *[str(x) for x in a[1:]])


def trace():
    p = SD + "/nbtrace.log"
    return text(p if os.path.exists(p) else SD + "/dump/nbtrace.log")


def fires(since):
    """{(node, coil): times} the game fired after `since` characters of the trace (`t n<node> 40 <coil> ..`)."""
    out, sel = {}, {}
    for m in re.finditer(r"n(\d+)\s+((?:[0-9a-f]{2} ?)+)", trace()):
        b = m[2].split()
        if b[0] == "c0":                    # where a shared coil's pulse goes ("DEMUX SOURCE" on The Walking Dead)
            sel[m[1]] = "".join(b[4:6])
        elif b[0] == "40" and len(b) > 2 and m.start() >= since:
            k = (int(m[1]), int(b[1], 16)) + ((sel[m[1]],) if b[1] == "01" and m[1] in sel else ())
            out[k] = out.get(k, 0) + 1
    return out


def shown(f):
    return ", ".join("node %d coil %d%s x%d" % (k[0], k[1], " to " + k[2] if k[2:] else "", n) for k, n in sorted(f.items())) or "nothing"


def ask(i):
    """Start mode i: its request file, written in the running game's own view of /dump."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.readlink("/proc/%s/root" % pid).startswith(SD + "/root") and text("/proc/%s/comm" % pid).strip() == "game":
                open("/proc/%s/root/connectivity/dump/drop%d.start" % (pid, i), "w").close()
                return
        except OSError:
            continue
    say("no game process to ask")


def move(i, busy, secs=2.5):
    m, t = len(text(X + "/mode.log")), len(trace())
    ask(i)
    time.sleep(secs)
    said = re.findall(r"drop targets: (.* asked.*)", text(X + "/mode.log")[m:])
    return {k: v for k, v in fires(t).items() if k not in busy}, "; ".join(said)[:200]


try:
    for _ in range(300):
        if "gate is in" in text(X + "/mode.log") or run.poll() is not None:
            break
        time.sleep(1)
    else:
        sys.exit("no game: " + text(OUT + "/run.log")[-400:])
    if run.poll() is not None:
        sys.exit("the run ended: " + text(OUT + "/run.log")[-400:])
    say("game up")
    time.sleep(60)
    press("gamesetup")     # Star Wars ELG's first boot: a held Start leaves its GAME SETUP screen
    playing = False
    for _ in range(4):
        press("coin", 4)
        time.sleep(2)
        t = len(trace())
        press("sw", "START BUTTON", 200)
        time.sleep(8)
        press("sw", "ACTION BUTTON", 200)
        time.sleep(12)
        ask(0)
        time.sleep(2)
        if re.search(r"drop targets: .* asked", text(X + "/mode.log")):
            playing = True
            break
    if not playing:
        sys.exit("no game started: " + text(X + "/mode.log")[-500:])
    say("in a game")
    time.sleep(4)
    t = len(trace())
    time.sleep(14)
    busy = set(fires(t))
    say("busy by themselves: " + (", ".join("node %d coil %d" % b[:2] for b in sorted(busy)) or "none"))
    table = json.loads(text(SD + "/switches.json"))
    rows = table.items() if isinstance(table, dict) else [(x[0], x[1:]) for x in table]
    first = re.compile("drop|crumb|bank|inline", re.I), re.compile("opto|target|tgt", re.I)
    cand = [(k, v) for k, v in rows if v[0] > 7 and not re.search("trough|shooter|button|eos|tilt|reset|slings|bumper|home|orbit|lane|ramp e", k, re.I)]
    cand.sort(key=lambda c: 0 if first[0].search(c[0]) else 1 if first[1].search(c[0]) else 2)
    say("switches: %s" % cand)

    def hold(v, on):
        press("set", v[0], v[1], int(on))

    held = None
    with open(D + "/moves.txt") as f:
        plan = [ln.split() for ln in f if ln.strip()]
    for i, bank, to in plan:
        i = int(i)
        if to in ("twice", "tilt") or bank == "*":
            continue
        idle, said = move(i, busy)
        if to == "down":
            note(bool(idle), bank + " down", "%s | %s" % (shown(idle), said))
            continue
        for k, v in sorted(cand, key=lambda c: bank not in c[0].lower()):
            hold(v, 1)
            time.sleep(1.5)
            got, said = move(i, busy)
            hold(v, 0)
            time.sleep(1.5)
            new = {c: n for c, n in got.items() if c not in idle}
            if new:
                held = v
                note(True, bank + " up", "%s held down -> %s (none down: %s) | %s" % (k, shown(new), shown(idle), said))
                break
        else:
            note(False, bank + " up", "no coil, %d switches tried (none down: %s) | %s" % (len(cand), shown(idle), said))
    for i, bank, to in plan:
        i = int(i)
        if to == "twice" or (bank == "*" and to == "up"):
            if held:
                hold(held, 1)
                time.sleep(1.5)
            got, said = move(i, busy)
            if held:
                hold(held, 0)
            time.sleep(1.5)
            note("too soon" in said if to == "twice" else bool(got), "twice at once" if to == "twice" else "all up",
                 "%s | %s" % (shown(got), said))
        elif to == "tilt":
            tilt = next((k for k, _v in rows if re.search("tilt", k, re.I) and not re.search("slam", k, re.I)), None)
            if tilt:
                ask(i)
                time.sleep(1.5)
                m = len(text(X + "/mode.log"))
                for _ in range(4):
                    press("sw", tilt, 150)
                    time.sleep(1.5)
                said = "; ".join(re.findall(r"drop targets: (.* asked.*)", text(X + "/mode.log")[m:]))[:200]
                note("tilted" in said or "no game in play" in said, "on a tilt", said or "nothing said")
    if run.poll() is not None:
        note(False, "alive", "the run ended")
finally:
    for a, b in ((X + "/mode.log", "mode.log"), (SD + "/switches.json", "switches.json"), (SD + "/nbtrace.log", "nbtrace.log")):
        if os.path.exists(a):
            shutil.copy(a, OUT + "/" + b)
    run.terminate()
    try:
        run.wait(20)
    except subprocess.TimeoutExpired:
        run.kill()
    time.sleep(2)
    sh("bash", T + "/s3slot.sh", "trim", N)
    shutil.rmtree(WORK, ignore_errors=True)
    print("S3DONE %s %s" % (os.path.basename(D), "BAD" if bad else "end"), flush=True)
