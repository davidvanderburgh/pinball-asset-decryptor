"""Practice mode (PAD-2745) proven in a grown Spike 1 game program on the emulator rig, hidden and muted.

    python3 proof_practice.py <card.iso> <grown dir: game + padvm/> <port .json> <out dir> <prefix>       (root, in WSL)

Opens the settings page with both flippers, then walks the port's whole "practice" list: a right flipper press for the
next mode, Start, the ball plunged, the mode watched until it is over, the ball drained, and the page back on the mode
that was played. The first mode is played with the flippers going, so it ends by its own rules; the others by Auto
Quit. Then the page is closed and one normal game is played to its end, counting its balls.

PROOF_FROM / PROOF_COUNT: only that part of the list. PROOF_NORMAL=0: no normal game. PROOF_FLIP=0: no mode is
played with the flippers. PROOF_KEEP=1: leave the rig up
(stop.sh ends every Spike 1 run in this WSL, so runs side by side set it)."""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
EMU = os.path.join(os.path.dirname(os.path.dirname(HERE)), "spike1_emu")
sys.path.insert(0, EMU)
import s1dmd                                                                          # noqa: E402

CARD, GROWN, PORT, OUT, PFX = sys.argv[1:6]
WORK = os.environ.setdefault("S1_WORK", "/home/david/s1emu_pad2745")
LOG, CAP = os.path.join(WORK, "game", "padvm", "padvm.log"), os.path.join(WORK, "spi0.cap")
T0 = time.time()
os.makedirs(OUT, exist_ok=True)
report = open(os.path.join(OUT, PFX + "_run.txt"), "w", buffering=1)
MODES = [m["name"] for m in json.load(open(PORT))["practice"]]


def say(text):
    print("[%4d] %s" % (time.time() - T0, text), flush=True)
    report.write("[%4d] %s\n" % (time.time() - T0, text))


def log():
    try:
        with open(LOG, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def until(test, secs):
    end = time.time() + secs
    while time.time() < end:
        got = test()
        if got:
            return got
        time.sleep(0.2)
    return None


def ball(*args):
    subprocess.run([sys.executable, os.path.join(EMU, "s1ball.py"), *args, "--work", WORK], stdout=subprocess.DEVNULL)


def buttons():
    with open(os.path.join(WORK, "s1switches.json")) as f:
        sw = json.load(f)
    def find(*names):
        return next(k.replace(",", ":") for k, v in sw.items() if v in names)
    plain = [k.replace(",", ":") for k, v in sw.items() 
             if isinstance(v, str) and re.search("SLING|BUMPER$", v)]      # no spinner: Thrones' mystery reels hold its timers
    return find("L. FLIPPER BUTTON"), find("R. FLIPPER BUTTON"), plain


def both(secs):
    for w in (LEFT, RIGHT):
        ball("press", w, str(secs))


def keeper():
    for _ in range(20):
        try:
            return json.load(open(os.path.join(WORK, "s1ball.state")))
        except (OSError, ValueError):
            time.sleep(0.1)
    raise SystemExit("no ball keeper")


def dots():
    return s1dmd.latest_frame(CAP)


shots = []


def home():
    """Every ball that is out goes back to the trough."""
    for _ in range(keeper()["nballs"]):
        if keeper()["balls"] >= keeper()["nballs"]:
            return
        ball("drain")
        time.sleep(0.5)


def page():
    """The settings page, by both flippers: held well past the 5 seconds, as the two presses do not begin together."""
    for _ in range(3):
        n = log().count("settings page: open")
        both(9)
        if until(lambda: log().count("settings page: open") > n, 15):
            time.sleep(5)                                   # the flippers let go
            return
        time.sleep(8)
    raise SystemExit("the page did not open")


def serve():
    until(lambda: keeper()["balls"] < keeper()["nballs"], 15)
    time.sleep(1)
    if keeper()["in_shooter"]:
        ball("plunge")


def bounce(test, secs):
    """The ball in play: a sling or a bumper now and then (the games wait for one), until *test* says so."""
    end, i = time.time() + secs, 0
    while time.time() < end and not test():
        ball("press", BUMPS[i % len(BUMPS)], "0.1")
        i += 1
        until(test, 0.6)
    return test()


def games():
    """Games started so far, by whichever of the log's two lines about it is ahead (a busy PC can lose one)."""
    got = log()
    return max(got.count("a game starts"), got.count("rules: game started"))


def start():
    n = games()
    for _ in range(4):
        ball("trough", str(keeper()["nballs"]))
        time.sleep(1)
        ball("start")
        if until(lambda: games() > n, 15):
            return True
        ball("coin", "4")
        time.sleep(6)
    return False


def game(name, flip):
    """One practice game of *name*; what the log says of it."""
    overs, at = log().count("the game is over"), len(log())
    shots.append(dots())
    if not start():
        return "NO GAME"
    new = lambda: log()[at:]                                                          # noqa: E731
    until(lambda: "practice: a game of" in new(), 3)
    if "practice: a game of %s\n" % name.upper() not in new():
        return "WRONG GAME " + " / ".join(x for x in new().splitlines() if "practice" in x)
    serve()
    ran = bounce(lambda: (" runs" in new() and "runs") or ("did NOT" in new() and "NOT STARTED"), 40)
    if not ran:
        say("  " + " / ".join(new().splitlines()[-4:]))
        home()
        return "NOTHING"
    t = time.time()
    for w in range(4):
        time.sleep(1.5)
        shots.append(dots())
    end = time.time() + 150
    while time.time() < end and "is over (" not in new():
        if flip:
            ball("press", RIGHT, "0.1")
            bounce(lambda: "is over (" in new(), 3)
        time.sleep(0.3)
        if ran != "runs":
            break
    secs = time.time() - t
    why = next((x.split("is over (")[1].split(")")[0] for x in new().splitlines() if "is over (" in x), "still on")
    for turn in range(12):
        # a ball that touches nothing is served again, and WWE asks for more hits than the others
        bounce(lambda: False, 1.3 if turn < 2 else 8)
        home()
        if until(lambda: log().count("the game is over") > overs, 5):
            break
        if keeper()["in_shooter"]:
            ball("plunge")
    else:
        return "%s, over after %d s (%s), THE GAME DID NOT END" % (ran, secs, why)
    back = until(lambda: "back to the page" in new(), 20)
    time.sleep(3)
    shots.append(dots())
    return "%s, over after %d s (%s), %s; balls started %d" % (ran, secs, why, "back on the page" if back else "NO PAGE",
                                                               new().count("practice: ball"))


env = dict(os.environ, S1_PAD_OVERLAY=GROWN, S1_PIVOT="1", PAD_HIDDEN="1", PAD_AUDIO="0",
           PAD_LABEL=os.environ.get("PAD_LABEL", "PAD-2745"))
ok = False
try:
    subprocess.run(["bash", "start.sh", CARD], cwd=EMU, env=env, check=True, stdin=subprocess.DEVNULL,
                   stdout=open(os.path.join(OUT, PFX + "_start.txt"), "w"), stderr=subprocess.STDOUT)
    if not until(lambda: os.path.exists(CAP) and os.path.getsize(CAP) > 2048 * 400 and log(), 240):
        raise SystemExit("no boot")
    say("booted")
    LEFT, RIGHT, BUMPS = buttons()
    time.sleep(20)
    ball("coin", "8")
    time.sleep(12)
    page()
    shots.append(dots())
    first, count = int(os.environ.get("PROOF_FROM", 0)), int(os.environ.get("PROOF_COUNT", 99))
    for _ in range(first):
        ball("press", RIGHT, "0.15")
        time.sleep(0.5)
    good = 0
    for i, name in list(enumerate(MODES))[first:first + count]:
        ball("press", RIGHT, "0.15")
        time.sleep(1)
        got = game(name, i == 0 and os.environ.get("PROOF_FLIP", "1") == "1")
        good += got.startswith("runs") and "back on the page" in got
        say("%2d %s: %s" % (i + 1, name, got))
        if "NO GAME" in got or "NO PAGE" in got or "DID NOT END" in got:
            break
        ball("coin", "10")
    say("%d of %d good" % (good, len(MODES[first:first + count])))
    if os.environ.get("PROOF_NORMAL", "1") == "1":
        page()
        shots.append(dots())
        overs, drains = log().count("the game is over"), 0
        at = len(log())
        if not start():
            raise SystemExit("no normal game")
        while log().count("the game is over") == overs and drains < 14:
            serve()
            bounce(lambda: False, 13)                                                 # past the ball save
            shots.append(dots())
            home()
            drains += 1
            until(lambda: log().count("the game is over") > overs, 6)
        say("a normal game after it: %d drains, practice said: %s" % (
            drains, [x for x in log()[at:].splitlines() if "practice" in x]))
    ok = True
finally:
    with open(os.path.join(OUT, PFX + "_padvm.log"), "w") as f:
        f.write(log())
    s1dmd.render_capture_montage(b"".join(x for x in shots if x), os.path.join(OUT, PFX + ".png"), max_frames=140, scale=2, gap=6)
    if os.environ.get("PROOF_KEEP") != "1":
        subprocess.run(["bash", "stop.sh"], cwd=EMU, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say("PROOF DONE" if ok else "PROOF FAILED")
