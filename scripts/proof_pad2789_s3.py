"""PAD-2789 on the Spike 3 emulator: When a drop target is hit in a real game, hidden and muted. As root in WSL.

    python3 scripts/proof_pad2789_s3.py <folder proof_pad2789_stage.py --spike3 made for one build> <card>

The steps are proof_pad2789_plan.py's, as on Spike 2 (proof_pad2789_job.sh); results.txt has a line a step."""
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
import proof_pad2789_plan as PL                         # noqa: E402
T = os.path.join(W, "tools", "spike3_emu")
OUT = os.path.join(D, "out")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
WORK = "/var/tmp/PAD-2789.s3." + os.path.basename(D)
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
env = dict(os.environ, PAD_LABEL="PAD-2789", PAD_HIDDEN="1", PAD_AUDIO="0",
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


def said(mark):
    return sorted(re.findall(r"DH (\w+)", text(X + "/mode.log")[mark:]))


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
        if re.search(r"drop targets: \S+ target \d+ is switch", text(X + "/mode.log")):     # read only in a game
            playing = True
            break
    if not playing:
        sys.exit("no game started: " + text(X + "/mode.log")[-500:])
    say("in a game")
    banks = PC.read_banks(D + "/banks.txt")

    time.sleep(3)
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
    place = {ids[k][0]: v for k, v in wired.items() if k in ids}
    for what, down, up, want in PL.plan(banks, ids):
        m = len(text(X + "/mode.log"))
        for ids_, on in ((down, 1), (up, 0)):
            for i in ids_:
                press("set", place[i][0], place[i][1], on)
        time.sleep(1.5)
        got = said(m)
        note(got == want, what, "%s%s" % (" ".join(got) or "nothing", "" if got == want else ", not %s" % (" ".join(want) or "nothing")))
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
