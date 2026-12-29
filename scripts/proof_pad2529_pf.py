#!/usr/bin/env python3
"""PAD-2529: room lights with no score feed on Pulp Fiction's rig (one slot, hidden, muted).

    proof_pad2529_pf.py <out dir> <light port> [seconds of random play]

The build must be prepared (tools/cgcpf_emu/prepare.py).  Random playfield switches, a second ball out of the trough, one
jackpot count raised in the game's memory if play brought none, tilts, game over.  PAD-Runtime, as root."""
import glob, os, random, re, shutil, struct, subprocess, sys, threading, time      # noqa: E401

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = os.path.join(W, "tools", "cgcpf_emu")
sys.path[:0] = [W, T]
import peek                                                      # noqa: E402
from pinball_decryptor.core import room_lights as RL             # noqa: E402
from pinball_decryptor.plugins.cgc import room_lights as RLA     # noqa: E402
from pinball_decryptor.plugins.cgc import score_feed as FEED     # noqa: E402

KEY, WHO, LOCK = "pulp_fiction", "PAD-2529", os.path.join(W, "tools", "spike2_emu", "riglock.sh")
NOT_PLAY = re.compile(r"trough|tilt|plumb|start|coin|outlane|shooter|launch|door|flip|button|service|enter|escape|jam|eos", re.I)


def say(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def lock(*a):
    return subprocess.run(["bash", LOCK, *a], capture_output=True, text=True).stdout


def raise_a_jackpot():
    """One more PF Frenzy jackpot for the player up, as the game itself counts it."""
    pid = max(int(p.split("/")[2]) for p in glob.glob("/proc/[0-9]*/maps") if "/pin/pin" in read(p))
    base = peek.guest_base(pid)
    with open("/proc/%d/mem" % pid, "r+b", buffering=0) as m:
        def word(a):
            m.seek(base + a)
            return struct.unpack("<I", m.read(4))[0]
        a = word(0x4503b8) + 4 * (7 + 23)
        n = word(a)
        m.seek(base + a), m.write(struct.pack("<I", n + 1))
    say("PF Frenzy jackpots", n, "->", n + 1)


def read(p):
    try:
        return open(p, errors="replace").read()
    except OSError:
        return ""


def main(out, port, secs=150):
    os.makedirs(out, exist_ok=True)
    slot = None
    while not slot:
        slot = (re.findall(r"^slot=(\d+)", lock("take", "--any", WHO, "room lights Pulp Fiction"), re.M) or [None])[0]
        slot or time.sleep(15)
    if slot == "0":
        sys.exit("slot 0 is not for proofs")

    def keep():
        while True:
            time.sleep(60)
            lock("use", slot, WHO, "room lights Pulp Fiction")
    threading.Thread(target=keep, daemon=True).start()
    f = "/var/tmp/pad_cgcpf/room%s" % slot
    os.environ.update(PAD_SLOT=slot, PAD_LABEL=WHO, PAD_HIDDEN="1", PAD_AUDIO="0", PAD_FEED_DIR=f, PAD_MODS=f)
    shutil.rmtree(f, ignore_errors=True)
    os.makedirs(f)
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", "127.0.0.1:%s" % port), RL.new_light("wled", "10.255.255.1")]
    with open(f + "/scorefeed.cfg", "w") as c:
        c.write("\n".join(["title %s" % RLA.name(KEY), "port %s" % FEED.SHORT[KEY]]
                          + RL.cfg_lines(RL.clean(rec), RLA.moments(KEY))) + "\n")
    shutil.copy(W + "/tools/cgc_emu/cgc_feed.so", f)
    lights = subprocess.Popen([sys.executable, W + "/tests/wled_stand_in.py", "--port", str(port), "--log",
                               out + "/light.jsonl"])

    def sw(*a):
        return subprocess.run([sys.executable, T + "/sw.py", *map(str, a)], capture_output=True, text=True).stdout

    def text():
        return "\n".join(read(p) for p in glob.glob("/var/tmp/pad_cgcpf/rig%s/**/*.log" % slot, recursive=True)
                         if "room lights" in read(p))

    def seen(what):
        return text().count("light 1 shows its %s look" % what)

    def wait(what, n, s):
        end = time.time() + s
        while time.time() < end and seen(what) <= n:
            time.sleep(.2)
        return seen(what) > n

    try:
        r = subprocess.run(["bash", T + "/run_game.sh"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        say("rig", slot, "run_game", (r.stdout.strip().splitlines() or ["-"])[-1])
        end = time.time() + 120
        while time.time() < end and "room lights: armed" not in text():
            time.sleep(1)
        follow = subprocess.Popen([sys.executable, W + "/scripts/proof_pad2616_follow.py", out + "/room.txt", "bash",
                                   T + "/roomwatch.sh", "follow"])
        for _ in range(6):
            [sw("coin") for _c in range(4)], time.sleep(1), sw("tap", "Start")
            if wait("playing", 0, 8):
                break
        say("a game is on")
        names = re.findall(r"^\s*\d+\s+(.+?)(?:\s{2,}.*)?$", sw("list"), re.M)
        play = [n.strip() for n in names if not NOT_PLAY.search(n)]
        time.sleep(3), sw("launch")
        end, n = time.time() + float(secs), 0
        while time.time() < end and not seen("jackpot"):
            sw("tap", random.choice(play), 80), sw("launch") if n % 8 == 7 else None
            n += 1
        say(n, "taps on", len(play), "switches; multiball", seen("multiball"), "jackpot", seen("jackpot"))
        if not seen("jackpot"):
            raise_a_jackpot(), say("jackpot light", wait("jackpot", 0, 4))
        if not seen("multiball"):
            sw("off", "Trough 3"), say("second ball out: multiball light", wait("multiball", 0, 5)), sw("on", "Trough 3")
            time.sleep(3)
        for _ in range(8):
            was, over = seen("tilt"), seen("over")
            for _t in range(5):
                sw("tap", "Plumb", 150), time.sleep(1.3)
            say("tilted" if wait("tilt", was, 3) else "no tilt")
            for _d in range(3):
                sw("drain"), time.sleep(1)
            if wait("over", over, 15):
                break
            sw("launch"), time.sleep(5)
        say("the game ended" if seen("over") else "the game did not end")
        time.sleep(3)
    finally:
        got = text()
        for z in glob.glob("/var/tmp/pad_cgcpf/rig%s/**/z4.log" % slot, recursive=True):
            print("the game's own log: TILT! x%d, jackpot effects started x%d" % (
                read(z).count("game_plumb_tilt: TILT!"), len(re.findall(r"gameFXProcStart: \S.*Jackpot", read(z)))))
        [subprocess.run(["bash", T + "/" + s], capture_output=True) for s in ("killgame.sh", "stop.sh")]
        lock("release", slot, WHO)
        lights.terminate()
        "follow" in locals() and follow.terminate()
        print("\n".join(ln[:170] for ln in got.splitlines() if "room lights" in ln or "game:" in ln))
        shutil.rmtree(f, ignore_errors=True)
        print("ALLDONE", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
