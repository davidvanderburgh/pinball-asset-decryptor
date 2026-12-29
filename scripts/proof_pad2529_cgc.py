#!/usr/bin/env python3
"""PAD-2529: room lights with no score feed on a Chicago Gaming remake's rig (one slot, hidden, muted).

    proof_pad2529_cgc.py <game> <build, as prepare.sh names it> <out dir> <light port> [seconds of play]

Random playfield switches are tapped until the game itself has had a multiball and a jackpot; then the balls drain, the
cabinet is tilted and the game is played out.  A second light never answers.  PAD-Runtime, as root."""
import json, os, random, re, shutil, subprocess, sys, threading, time      # noqa: E401

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, W)
from pinball_decryptor.core import room_lights as RL             # noqa: E402
from pinball_decryptor.plugins.cgc import room_lights as RLA     # noqa: E402
from pinball_decryptor.plugins.cgc import score_feed as FEED     # noqa: E402

T, WHO = os.path.join(W, "tools", "cgc_emu"), os.environ.get("PAD_LABEL", "PAD-2529")
LOCK = os.path.join(W, "tools", "spike2_emu", "riglock.sh")
NOT_PLAY = re.compile(r"TROUGH|TILT|START|COIN|OUTLANE|OUT LANE|SHOOTER|LAUNCH|PLUNGE|ALWAYS|NOT USED|UNUSED|DOOR|TICKET"
                      r"|BUY|FLIP|BUTTON|DRAIN", re.I)


def say(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def main(key, build, out, port, secs=300):
    os.makedirs(out, exist_ok=True)
    slot = None
    while not slot:
        r = subprocess.run(["bash", LOCK, "take", "--any", WHO, "room lights %s" % key], capture_output=True, text=True)
        slot = (re.findall(r"^slot=(\d+)", r.stdout, re.M) or [None])[0]
        slot or time.sleep(15)
    if slot == "0":
        sys.exit("slot 0 is not for proofs")

    def keep():                                 # the slot stays ours while the run lasts
        while True:
            time.sleep(60)
            subprocess.run(["bash", LOCK, "use", slot, WHO, "room lights %s" % key], capture_output=True)
    threading.Thread(target=keep, daemon=True).start()
    f = "/var/tmp/pad_cgc/room%s" % slot
    log = f + "/log"
    os.environ.update(PAD_SLOT=slot, PAD_LABEL=WHO, PAD_HIDDEN="1", PAD_AUDIO="0", PAD_MODS=f, PAD_FEED_DIR=f,
                      PAD_FEED_LOG=log)
    shutil.rmtree(f, ignore_errors=True)
    os.makedirs(f)
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", "127.0.0.1:%s" % port), RL.new_light("wled", "10.255.255.1")]
    with open(f + "/scorefeed.cfg", "w") as c:
        c.write("\n".join(["title %s" % RLA.name(key), "port %s" % FEED.SHORT[key]]
                          + RL.cfg_lines(RL.clean(rec), RLA.moments(key))) + "\n")
    shutil.copy(T + "/cgc_feed.so", f)
    subprocess.run(["chmod", "-R", "a+rwX", f])
    lights = subprocess.Popen([sys.executable, W + "/tests/wled_stand_in.py", "--port", str(port), "--log",
                               out + "/light.jsonl"])

    def sh(name, *a):
        return subprocess.run(["bash", T + "/" + name, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def sw(*a):
        return subprocess.run([sys.executable, T + "/sw.py", *map(str, a)], capture_output=True, text=True).stdout

    def text():
        try:
            return open(log, errors="replace").read()
        except OSError:
            return ""

    def seen(what):
        return text().count("light 1 shows its %s look" % what)

    def wait(what, n, secs):
        end = time.time() + secs
        while time.time() < end and seen(what) <= n:
            time.sleep(.2)
        return seen(what) > n

    def balls():
        return json.loads(sw("state"))["balls"]

    try:
        say("rig", slot, "run_game", (sh("run_game.sh", build).stdout.strip().splitlines() or ["-"])[-1])
        end = time.time() + 120
        while time.time() < end and "room lights: armed" not in text():
            time.sleep(1)
        follow = subprocess.Popen([sys.executable, W + "/scripts/proof_pad2616_follow.py", out + "/room.txt", "bash",
                                   T + "/roomwatch.sh", "follow"])
        time.sleep(10)
        for _ in range(8):
            sw("coin", 4), time.sleep(1.5), sw("tap", "start", 200)
            if wait("playing", 0, 8):
                break
        say("a game is on")
        with open("/var/tmp/pad_cgc/rig%s/names.json" % slot) as n:
            play = [k for k, v in json.load(n)["switches"].items() if not NOT_PLAY.search(v)]
        want = [m for m in ("multiball", "jackpot") if m in RLA.moments(key)]
        sw("plunge")
        end, n = time.time() + float(secs), 0
        while time.time() < end and not all(map(seen, want)):
            sw("tap", random.choice(play), 60)
            n += 1
            if n % 4 == 0 and balls()["shooter"]:
                sw("plunge")
            if n % 40 == 0 and re.findall(r"shows its (\w+) look", text())[-1:] == ["over"]:
                sw("coin", 2), time.sleep(1), sw("tap", "start", 200), time.sleep(4), sw("plunge")
        say(n, "taps;", ", ".join("%s %d" % (m, seen(m)) for m in want))
        for _ in range(8):
            if balls()["in_play"] <= 1:
                break
            sw("drain"), time.sleep(1.5)
        say("down to", balls())
        time.sleep(4)
        for ball in range(8):
            over = seen("over")
            if "tilt" in RLA.moments(key):
                was = seen("tilt")
                for _ in range(5):
                    sw("tap", 14, 150), time.sleep(1.5)
                say("tilted" if wait("tilt", was, 3) else "no tilt")
            for _ in range(5):
                balls()["in_play"] and sw("drain")
                time.sleep(1)
            if wait("over", over, 14):
                break
            sw("plunge"), time.sleep(5)
        say("the game ended" if seen("over") else "the game did not end")
        time.sleep(4)
    finally:
        sh("killgame.sh"), sh("stop.sh")
        subprocess.run(["bash", LOCK, "release", slot, WHO], capture_output=True)
        lights.terminate()
        "follow" in locals() and follow.terminate()
        for ln in text().splitlines():
            if "room lights" in ln or "game:" in ln:
                print(ln[:170])
        shutil.copy(log, out + "/pad.log")
        shutil.rmtree(f, ignore_errors=True)
        print("ALLDONE", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
