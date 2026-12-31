"""The score feed (PAD-2575) proven in a grown Spike 1 game program on the emulator rig, hidden and muted.

    python3 proof_scorefeed.py <card.iso> <grown dir: game + padvm/> <out dir> <prefix>       (root, in WSL)

A pty stands in for the USB serial adapter at the game's /dev/ttyUSB0. What comes out of it goes down a second pty to
the real relay program (resources/score_relay), which posts to a server here. Three games are played to their end:

  1  one player; the server says 500 to the first post, so the relay has to try again
  2  two players
  3  one player, the adapter's buffer full so it takes nothing, then pulled out

PROOF_LIVE=1 (PAD-2669): the program has the "Also during the game" tick. What came during a game goes to <prefix>_live.json,
timed against the lines of the game's log, and the topper screen's moments are made from it. PROOF_START="node:idx" is a
switch that starts a custom mode, pressed on every ball; "a,b" presses b once a's mode has had 11 seconds. PROOF_SKIP_TWO=1 leaves the second game out.

stop.sh ends every Spike 1 run in this WSL, so nothing else may be using the rig."""
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
EMU = os.path.join(REPO, "tools", "spike1_emu")
sys.path.insert(0, EMU)
import s1dmd                                                                          # noqa: E402

CARD, GROWN, OUT, PFX = sys.argv[1:5]
WORK = os.environ.setdefault("S1_WORK", "/home/david/s1emu_pad2575")
LOG = os.path.join(WORK, "game", "padvm", "padvm.log")
CAP = os.path.join(WORK, "spi0.cap")
T0 = time.time()
os.makedirs(OUT, exist_ok=True)
report = open(os.path.join(OUT, PFX + "_run.txt"), "w", buffering=1)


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
        time.sleep(0.3)
    return None


def ball(*args):
    subprocess.run([sys.executable, os.path.join(EMU, "s1ball.py"), *args, "--work", WORK], stdout=subprocess.DEVNULL)


# ---- the server, the adapter and the relay ---------------------------------------------------------------------------
posts, answers = [], [500]
LIVE, during, lines = os.environ.get("PROOF_LIVE") == "1", [], []        # (when, post), (when, line of the log)


class Server(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if b'"event"' in body:                                         # during a game: not a report
            during.append((time.time() - T0, json.loads(body)))
            self.send_response(204)
            self.end_headers()
            return
        code = answers.pop(0) if answers else 204
        posts.append((code, self.path, body))
        self.send_response(code)
        self.end_headers()

    def log_message(self, *a):
        pass


server = http.server.HTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
usb_m, usb_s = os.openpty()
rel_m, rel_s = os.openpty()
tty.setraw(usb_s)
tty.setraw(rel_s)
os.chmod(os.ttyname(usb_s), 0o666)
reading, raw = threading.Event(), bytearray()
reading.set()


def adapter():
    while True:
        if not reading.is_set():
            time.sleep(0.1)
            continue
        try:
            got = os.read(usb_m, 4096)
        except OSError:
            return
        raw.extend(got)
        os.write(rel_m, got)


threading.Thread(target=adapter, daemon=True).start()
with open(os.path.join(REPO, "pinball_decryptor", "resources", "score_relay", "score_relay.py"), encoding="utf-8") as f:
    prog = f.read()
prog = re.sub(r'(?m)^URL = "[^"]*"', 'URL = "http://127.0.0.1:%d/scores"' % server.server_port, prog)
prog = re.sub(r'(?m)^PORT = "[^"]*"', 'PORT = "%s"' % os.ttyname(rel_s), prog)
relay_py = os.path.join(OUT, PFX + "_relay.py")
with open(relay_py, "w", encoding="utf-8") as f:
    f.write(prog)
relay = subprocess.Popen([sys.executable, "-u", relay_py], stdout=open(os.path.join(OUT, PFX + "_relay.txt"), "w"),
                         stderr=subprocess.STDOUT)


# ---- the game --------------------------------------------------------------------------------------------------------
def dmd_rate(secs=5):
    a = os.path.getsize(CAP)
    time.sleep(secs)
    return (os.path.getsize(CAP) - a) / secs / 2048


def shots():
    """Playfield switches worth points, as node:index, from the live or the curated map."""
    found = []

    def walk(x, key=None):
        if isinstance(x, dict):
            name = str(x.get("name") or x.get("label") or "")
            node, idx = x.get("node"), x.get("idx", x.get("index", x.get("num")))
            if node is not None and idx is not None:
                found.append((name, "%s:%s" % (node, idx)))
            for k, v in x.items():
                if isinstance(v, str) and re.fullmatch(r"\d+[:,]\d+", str(k)):
                    found.append((v, k.replace(",", ":")))
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
    for path in (os.path.join(WORK, "s1switches.json"),):
        try:
            walk(json.load(open(path)))
        except (OSError, ValueError):
            pass
    good = [w for n, w in found if re.search(r"spinner|target|bumper|\bpop|sling|lane|orbit|ramp", n, re.I)
            and not re.search(r"shooter|trough|outlane|drain", n, re.I)]
    return good[:10]


def keeper():
    """The rig's ball keeper: balls in the trough, how many there are, one waiting in the shooter lane."""
    for _ in range(20):
        try:
            return json.load(open(os.path.join(WORK, "s1ball.state")))
        except (OSError, ValueError):
            time.sleep(0.1)
    raise SystemExit("no ball keeper")


def watch():
    """When each line about a game came into the game's log."""
    n = 0
    while True:
        got = log().splitlines()
        lines.extend((time.time() - T0, x) for x in got[n:] if re.search("game|KAIJU|score feed", x))
        n = len(got)
        time.sleep(0.03)


def play(number, players, before_end=None):
    starts, overs = log().count("a game starts"), log().count("the game is over")
    for _ in range(3):
        ball("coin", str(4 * players + 2))                            # a credit for each player
        time.sleep(7 * players)
        ball("trough", str(keeper()["nballs"]))                       # GOT's coin counter coil reads as a ball kick
        time.sleep(3)
        ball("start")
        if until(lambda: log().count("a game starts") > starts, 25):
            break
    else:
        raise SystemExit("no game started")
    say("game %d started" % number)
    time.sleep(3)
    for _ in range(players - 1):
        ball("start")
        time.sleep(3)
    if before_end:
        before_end()
    hit = shots()
    end = time.time() + 200 * max(2, players)                         # a second Start press may have let a player in
    turn = 0
    while log().count("the game is over") == overs:
        if time.time() > end:
            raise SystemExit("game %d did not end" % number)
        until(lambda: keeper()["balls"] < keeper()["nballs"], 12)     # the game serves; never feed it a second ball
        if keeper()["in_shooter"]:
            ball("plunge")
        time.sleep(2)
        if os.environ.get("PROOF_START"):
            for k, w in enumerate(os.environ["PROOF_START"].split(",")):
                time.sleep(11 if k else 0)                            # the mode before it has run out
                ball("press", w, "0.15")
                time.sleep(1)
        for w in hit[turn % 3:][:5 + turn % 4]:
            ball("press", w, "0.15")
            time.sleep(0.45)
        time.sleep(1)
        for _ in range(keeper()["nballs"]):                           # every ball that is out comes home
            if keeper()["balls"] >= keeper()["nballs"]:
                break
            ball("drain")
            time.sleep(0.5)
        turn += 1
        until(lambda: log().count("the game is over") > overs, 6)
    at = os.path.getsize(CAP)
    say("game %d over after %d drains" % (number, turn))
    return at


def pictures(name, at, secs=14):
    """The dots from two seconds before the game's end on."""
    time.sleep(secs)
    with open(CAP, "rb") as f:
        f.seek(max(0, at - at % 2048 - 2048 * 60 * 12))
        data = f.read()
    n, out = len(data) // 2048, []
    last = None
    for i in range(0, n, 45):
        fr = data[i * 2048:(i + 1) * 2048]
        if fr != last and not s1dmd.frame_is_blank(fr):
            out.append(fr)
        last = fr
    s1dmd.render_capture_montage(b"".join(out), os.path.join(OUT, "%s_%s.png" % (PFX, name)), max_frames=40, scale=2, gap=6)


env = dict(os.environ, S1_PAD_OVERLAY=GROWN, S1_TTYUSB0=os.ttyname(usb_s), S1_PIVOT=os.environ.get("S1_PIVOT", "1"), PAD_HIDDEN="1", PAD_AUDIO="0",
           PAD_LABEL=os.environ.get("PAD_LABEL", "PAD-2575"))
ok = False
try:
    with open(os.path.join(OUT, PFX + "_start.log"), "w") as f:
        subprocess.run(["bash", "start.sh", CARD], cwd=EMU, env=env, stdout=f, stderr=subprocess.STDOUT,
                       stdin=subprocess.DEVNULL)
    say("rig up")
    if not until(lambda: "score feed ready" in log(), 300):
        raise SystemExit("the feed never said it was ready:\n" + log()[-600:])
    say("the feed is ready in the game program")
    if LIVE:
        threading.Thread(target=watch, daemon=True).start()
    until(shots, 240)
    say("switches: %s" % shots())
    time.sleep(15)
    say("dots a second, before any game: %.1f" % dmd_rate())

    first = 0
    if not os.environ.get("PROOF_ONLY_TWO"):
        at = play(1, 1)
        pictures("game1", at)
        until(lambda: any(c == 204 for c, _p, _b in posts), 30)
        say("posts after game 1: %s" % posts)
        first = len(posts)
    if not os.environ.get("PROOF_SKIP_TWO"):
        at = play(2, 2)
        pictures("game2", at)
        until(lambda: any(c == 204 for c, _p, _b in posts[first:]), 30)
        if not any(b'"players":2' in b for _c, _p, b in posts[first:]):
            raise SystemExit("no report of a two-player game: %s" % posts[first:])
        say("posts after game 2: %s" % posts[first:])

    def full():
        reading.clear()
        time.sleep(0.5)
        os.set_blocking(usb_s, False)
        put = 0
        try:
            while True:
                put += os.write(usb_s, b"\xff" * 64)
        except BlockingIOError:
            say("the adapter is full (%d bytes nobody reads)" % put)
        if LIVE:                                                      # lines are waiting to go out by now
            time.sleep(4)
            say("dots a second, a live line stuck: %.1f" % dmd_rate())
    at = play(3, 1, full)
    say("dots a second, the adapter taking nothing: %.1f" % dmd_rate())
    os.close(usb_m)
    os.close(usb_s)
    say("the adapter is pulled out")
    until(lambda: "not sent" in log(), 60)
    say("dots a second, after it: %.1f" % dmd_rate())
    raw_path = os.path.join(OUT, PFX + "_serial.bin")
    with open(raw_path, "wb") as f:
        f.write(raw)
    ok = True
finally:
    if LIVE:
        sys.path.insert(0, REPO)
        from pinball_decryptor.core import topper
        m = topper.Moments()
        for _t, d in during:
            m.heard("10.0.0.5", d)
        with open(os.path.join(OUT, PFX + "_live.json"), "w") as f:
            json.dump({"during": during, "log": lines, "clips": [(x["what"], x["mode"]) for x in m.view(within=1e9)]}, f, indent=0)
    with open(os.path.join(OUT, PFX + "_padvm.log"), "w") as f:
        f.write(log())
    say("the game's log:\n" + "\n".join(x for x in log().splitlines() if "score feed" in x or "game" in x)[-1800:])
    relay.terminate()
    subprocess.run(["bash", "stop.sh"], cwd=EMU, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    g = os.path.join(WORK, "game")
    if os.path.exists(os.path.join(g, "game.stock")):
        os.replace(os.path.join(g, "game.stock"), os.path.join(g, "game"))
    say("PROOF DONE" if ok else "PROOF FAILED")
