"""PAD-2739 on the Spike 3 emulator: the drop target conditions in a real game, hidden and muted. As root in WSL.

    python3 scripts/proof_pad2739_s3.py <folder proof_pad2739_stage.py --spike3 made for one build> <card>

As proof_pad2739_job.sh: each target's switch held closed in turn, whole banks, none; results.txt has a line a step."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

D, CARD = os.path.abspath(sys.argv[1]), sys.argv[2]
W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(W, "scripts"))
import proof_pad2739_check as PC                        # noqa: E402
T = os.path.join(W, "tools", "spike3_emu")
OUT = os.path.join(D, "out")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
WORK = "/var/tmp/PAD-2739.s3." + os.path.basename(D)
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
env = dict(os.environ, PAD_LABEL="PAD-2739", PAD_HIDDEN="1", PAD_AUDIO="0",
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


def ask():
    """Start the mode: its request file, written in the running game's own view of /dump."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.readlink("/proc/%s/root" % pid).startswith(SD + "/root") and text("/proc/%s/comm" % pid).strip() == "game":
                open("/proc/%s/root/connectivity/dump/dropst.start" % pid, "w").close()
                return
        except OSError:
            continue
    say("no game process to ask")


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
        press("sw", "START BUTTON", 200)
        time.sleep(8)
        press("sw", "ACTION BUTTON", 200)
        time.sleep(12)
        ask()
        time.sleep(2)
        if re.search(r"DS end", text(X + "/mode.log")):
            playing = True
            break
    if not playing:
        sys.exit("no game started: " + text(X + "/mode.log")[-500:])
    say("in a game")
    banks = PC.read_banks(D + "/banks.txt")

    def said():
        m = len(text(X + "/mode.log"))
        ask()
        for _ in range(16):
            time.sleep(0.5)
            if "DS end" in text(X + "/mode.log")[m:]:
                break
        time.sleep(1.5)
        return text(X + "/mode.log")[m:]

    time.sleep(3)
    said()
    ids = PC.switches(text(X + "/mode.log"))
    say("switches: %s" % sorted(ids.items()))
    table = json.loads(text(SD + "/switches.json"))
    rows = [(v[0], v[1], k) for k, v in table.items()] if isinstance(table, dict) else [(x[1], x[2], x[0]) for x in table]
    say("switch list: %s" % [r for r in rows if r[0] > 7])
    names = {(n, b): k for n, b, k in rows}
    wired = {}                       # (bank, target) -> (board, input), the port's; the title's own list says its name
    for b, places in re.findall(r"^text drop_(\w+)_sw b (\S+) ", text(D + "/game.port"), re.M):
        for k, p in enumerate(places.split(",")):
            wired[b, k + 1] = tuple(int(x) for x in p.split(":"))
            say("%s target %d is on %s: %s" % (b, k + 1, p, names.get(wired[b, k + 1])))
    if not ids:
        sys.exit("switches not found: " + text(X + "/mode.log")[-600:])
    for bank, held in PC.plan(banks):
        keys = [(b, k + 1) for b, n in banks for k in range(len(n)) if bank == "*" or (b == bank and k + 1 in held)]
        where = [wired.get(k) for k in keys]
        if None in where:
            note(False, "%s:%s" % (bank, held), "no wiring: %s" % keys)
            continue
        for v in where:
            press("set", v[0], v[1], 1)
        time.sleep(1)
        why = PC.wrong(banks, bank, held, said())
        if why:
            why = PC.wrong(banks, bank, held, said())
        for v in where:
            press("set", v[0], v[1], 0)
        time.sleep(1)
        note(not why, "%s:%s" % (bank, held), "%s %s" % ([(ids[k][0], names.get(wired[k])) for k in keys], why))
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
