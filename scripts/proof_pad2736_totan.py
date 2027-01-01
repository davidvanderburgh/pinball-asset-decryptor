"""PAD-2736 rig proof on Pedretti's Tales of the Arabian Nights (root, PAD-Runtime; hidden, muted):

    python3 scripts/proof_pad2736_totan.py <update.zip from proof_pad2736_totan_stage.py> <out dir> names|votes [secs]

names: the phone page's own server gives Ann +3 and Bob -3; each starts ALPHA on their ball, then the names are cleared
and the operator's row counts again.  votes: the app's Twitch votes, one after another.  The game has a network of its
own with nothing in it, so the server runs in there with it.  film.bin has the display, for the motion picture."""
import json
import os
import random
import re
import struct
import subprocess
import sys
import threading
import time
import zlib

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T, LOCK, WHO = W + "/tools/pedretti_emu", W + "/tools/spike2_emu/riglock.sh", "PAD-2736-" + os.path.basename(sys.argv[2])
ZIP, OUT, WHAT = sys.argv[1], sys.argv[2], sys.argv[3]
SECS = float(sys.argv[4]) if len(sys.argv) > 4 else 120
PORT, ROOT = "8765", "/var/tmp/PAD-2736-ped"
sys.path.insert(0, W + "/tools/cgc_emu")
from cgcshot import read_front  # noqa: E402

ids = json.load(open(T + "/modes/ports/TOTAN.json"))["switch_ids"]
t0 = time.time()
#: brings the game's own empty network up, with 10.27.36.1 on it (PAD-Runtime has no ip command)
UP = """import fcntl, socket, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
fcntl.ioctl(s, 0x8914, struct.pack("16sH14x", b"lo", 0x49))
fcntl.ioctl(s, 0x8916, struct.pack("16sH2s4s8x", b"lo:1", socket.AF_INET, bytes(2), socket.inet_aton("10.27.36.1")))"""


def say(*a):
    print("[%4d]" % (time.time() - t0), *a, flush=True)


def text(p):
    try:
        return open(p, errors="replace").read()
    except OSError:
        return ""


def main():
    os.makedirs(OUT, exist_ok=True)
    slot = None
    while not slot:
        r = subprocess.run(["bash", LOCK, "take", "--any", WHO, "Arabian Nights %s" % WHAT], capture_output=True, text=True)
        slot = (re.findall(r"^slot=(\d+)", r.stdout, re.M) or [None])[0]
        slot or time.sleep(10)
    if slot == "0":
        subprocess.run(["bash", LOCK, "release", slot, WHO])
        sys.exit("slot 0 is not for proofs")
    over, procs = threading.Event(), []

    def keep():
        while not over.wait(50):
            subprocess.run(["bash", LOCK, "use", slot, WHO, "Arabian Nights %s" % WHAT], capture_output=True)
    threading.Thread(target=keep, daemon=True).start()
    os.environ.update(PAD_SLOT=slot, PAD_LABEL="PAD-2736", PAD_PROOF_HOME="10.27.36.1", PAD_HIDDEN="1", PAD_VISIBLE="0", PAD_AUDIO="0", PED_ROOT=ROOT)
    rig, nv = "%s/rig%s" % (ROOT, slot), "%s/nv%s" % (ROOT, slot)

    def sh(name, *a):
        return subprocess.run(["bash", T + "/" + name, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def ctl(*a):
        return sh("ctl.sh", *a).stdout

    def tap(n, secs=0.15):
        n = ids.get(n, n)
        ctl("sw %s 1" % n)
        time.sleep(secs)
        ctl("sw %s 0" % n)
        time.sleep(0.4)

    def logs(name):
        r = subprocess.run("find %s %s -name %s 2>/dev/null" % (rig, nv, name), shell=True, capture_output=True, text=True)
        return "".join(text(p) for p in r.stdout.split())
    try:
        say("rig", slot, "booting")
        r = sh("watch.sh", ZIP)
        say("watch", r.returncode, (r.stdout + r.stderr).strip().split("\n")[-1][:200])
        if r.returncode:
            return
        pid = text(rig + "/game.pid").strip()
        net = ["nsenter", "-t", pid, "-n"]
        subprocess.run(net + [sys.executable, "-c", UP], check=True)
        server = [W + "/scripts/proof_pad2655_server.py", PORT, OUT] if WHAT == "names" else \
                 [W + "/scripts/proof_pad2555_server.py", PORT, OUT + "/server", OUT + "/rounds.json"]
        with open(OUT + "/rounds.json", "w") as f:          # the last one stays
            json.dump([{"on": ["award points", "award save", "handicap points", "handicap lights"], "seconds": 10}] * 2, f)
        procs.append(subprocess.Popen(net + [sys.executable] + server, stdout=open(OUT + "/server.out", "w"),
                                      stderr=subprocess.STDOUT))

        def phone(*a):
            r = subprocess.run(net + [sys.executable, W + "/scripts/proof_pad2655_phone.py", PORT, *a], capture_output=True,
                               text=True)
            say("phone:", (r.stdout or r.stderr[-300:]).strip().replace("\n", " | "))

        def film():
            with open(OUT + "/film.bin", "wb") as o:
                while not over.wait(0.05):
                    try:
                        w, h, pitch, _n, data = read_front(rig + "/fb")
                    except (OSError, SystemExit, struct.error):
                        continue
                    small = b"".join(memoryview(data)[y * pitch:y * pitch + w * 2].cast("H")[::2].tobytes()
                                     for y in range(0, h, 2))
                    z = zlib.compress(small, 1)
                    o.write(struct.pack("<II", int((time.time() - t0) * 1000), len(z)) + z)
        threading.Thread(target=film, daemon=True).start()
        time.sleep(2)
        if WHAT == "names":
            phone("Ann:3", "Bob:-3")
        for _ in range(6):
            tap(4)
        for _ in range(8):
            tap("start_button")
            time.sleep(3)
            if "game: on" in logs("feed.log"):
                break
        say("game on:", "game: on" in logs("feed.log"))
        if WHAT == "names":
            tap("start_button")
            time.sleep(4)

        def alpha(who):
            n = len(re.findall(r"Alpha started|ALPHA", logs("rules.log")))
            for _ in range(4):
                tap("genie_standup")
                time.sleep(2)
                if len(re.findall(r"Alpha started|ALPHA", logs("rules.log"))) > n:
                    break
            sh("shot.sh", "%s/%s.png" % (OUT, who))
            say(who, "|", " | ".join(logs("rules.log").strip().split("\n")[-2:])[-300:])

        def ball_over(pattern):
            n = len(re.findall(pattern, logs("rules.log")))
            for _ in range(6):
                for _ in range(4):
                    tap("plumb_bob_tilt")
                    time.sleep(1.2)
                ctl("drain")
                time.sleep(9)
                if len(re.findall(pattern, logs("rules.log"))) > n:
                    return
                ctl("plunge")
                time.sleep(3)
            say("NOT SEEN:", pattern)
        ctl("plunge")
        time.sleep(5)
        if WHAT == "names":
            alpha("ann")
            ball_over("ball 1, player 2")
            ctl("plunge")
            time.sleep(4)
            alpha("bob")
            phone()
            ball_over("ball [12], player 1")
            ctl("plunge")
            time.sleep(4)
            alpha("none")
        else:
            play = [v for k, v in ids.items() if not re.search("trough|outlane|start|tilt|door|always|shooter|eject|lock", k)]
            t1 = time.time()
            while time.time() - t1 < SECS:
                tap(random.choice(play), 0.06)
                time.sleep(0.8)
    finally:
        for name in ("feed.log", "rules.log"):
            open(OUT + "/" + name, "w").write(logs(name))
        over.set()
        time.sleep(0.3)
        for p in procs:
            p.kill()
        sh("killgame.sh")
        sh("stop.sh")
        subprocess.run(["bash", LOCK, "release", slot, WHO], capture_output=True)
        print("\n".join(x[:200] for x in text(OUT + "/feed.log").split("\n") if re.search("names:|chat:|game:|feed", x))[:4000])
        print(text(OUT + "/rules.log")[-2500:])
        say("PROOF DONE")


main()
