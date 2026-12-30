#!/usr/bin/env python3
"""PAD-2750: what a Chicago Gaming remake posts as its custom modes end, given to the app's trophies: two players on the
rig (one slot, hidden, muted). WON has only its time; LOST scores at its switch and
ends with the ball.

    proof_pad2750_cgc.py <build, as prepare.sh names it> <port label> <out dir> <server port> <WON's switch> <LOST's switch>

The modes are built into a rules library as the Write builds it and loaded with the shipped feed. Ubuntu, as root."""
import glob, os, re, shutil, subprocess, sys, threading, time      # noqa: E401

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2580_cgc as P                                    # noqa: E402

W, T, LOCK, MK, M = P.W, P.T, P.LOCK, P.MK, P.M
WHO = "PAD-2750-cgc"
say = P.say


def build(build_dir, label, out, first, start):
    """proof_pad2580_cgc.build_modes with this ticket's two modes in place of the label's starter modes."""
    copy = shutil.copytree

    def one_mode(src, dst, *a, **k):
        r = copy(src, dst, *a, **k)
        for p in glob.glob(dst + "/*.mode"):
            os.remove(p)
        for name, text in (("1_won", "name = WON\nstart = %s\nshots = %s\npoints = 10\nseconds = 8\n" % (first, first)),
                           ("2_lost", "name = LOST\nstart = %s\nshots = %s\npoints = 1000\nseconds = 300\ncomplete = 50\n" % (start, start))):
            with open("%s/%s.mode" % (dst, name), "w") as f:
                f.write(text)
        return r
    keep = P.re.sub
    shutil.copytree = one_mode
    P.re = type("NoSub", (), {"sub": staticmethod(lambda a, b, text: text)})       # 2580 shortens its modes to 12 s
    try:
        return P.build_modes(build_dir, label, out)
    finally:
        shutil.copytree, P.re = copy, re
        assert re.sub is keep


def main(name, label, out, port, first, start):
    pf = label.startswith("PF")
    root, tools = ("/var/tmp/pad_cgcpf", os.path.join(W, "tools", "cgcpf_emu")) if pf else ("/var/tmp/pad_cgc", T)
    bd = os.path.join(root, "cache", name)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    lib = build(glob.glob(P.MM_LIBS)[0] if pf else bd, label, out, first, start)
    ids = MK.load_port(label)["switch_ids"]
    slot = None
    while not slot:
        r = subprocess.run(["bash", LOCK, "take", "--any", WHO, "mode results %s" % label], capture_output=True, text=True)
        slot = (re.findall(r"^slot=(\d+)", r.stdout, re.M) or [None])[0]
        slot or time.sleep(10)
    if slot == "0":
        subprocess.run(["bash", LOCK, "release", slot, WHO])
        sys.exit("slot 0 is not for proofs")
    over = threading.Event()

    def keep():
        while not over.wait(50):
            subprocess.run(["bash", LOCK, "use", slot, WHO, "mode results %s" % label], capture_output=True)
    threading.Thread(target=keep, daemon=True).start()
    f, rig = "%s/named%s" % (root, slot), root + "/rig" + slot
    shutil.rmtree(f, ignore_errors=True)
    os.makedirs(f)
    os.environ.update(PAD_SLOT=slot, PAD_LABEL="PAD-2750", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_MODS=f, PAD_FEED_DIR=f,
                      PAD_FEED_LOG=f + "/log")
    log = rig + "/io/feed.log" if pf else f + "/log"
    with open(f + "/scorefeed.cfg", "w") as c:
        c.write("feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (port, label))
    shutil.copy(T + "/cgc_feed.so", f)
    shutil.copy(lib, f)
    subprocess.run(["chmod", "-R", "a+rwX", f])
    srv = subprocess.Popen([sys.executable, W + "/scripts/proof_pad2750_server.py", port, out],
                           stdout=open(out + "/server.out", "w"), stderr=subprocess.STDOUT)

    def sh(n, *a):
        return subprocess.run(["bash", tools + "/" + n, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def sw(*a):
        return subprocess.run([sys.executable, tools + "/sw.py", *a], capture_output=True, text=True).stdout

    def text(p):
        try:
            return open(p, errors="replace").read()
        except OSError:
            return ""

    def rules():
        return "".join(text(p) for p in glob.glob(rig + "/**/pad_vm/rules.log", recursive=True))

    def told(event):
        return text(out + "/posts.jsonl").count('"event": "%s"' % event)

    def upto(event, n, secs):
        end = time.time() + secs
        while told(event) < n and time.time() < end:
            time.sleep(0.3)
        return told(event) >= n

    def turn(n):
        sw(launch)
        time.sleep(4)
        for _ in range(4):
            sw("tap", str(ids[first]), "80")
            if upto("mode_start", n * 2 - 1, 2):
                break
        upto("mode_result", n * 2 - 1, 25) or say("WON not told on turn", n)
        for _ in range(3):
            sw("tap", str(ids[start]), "80")
            time.sleep(1.5)
        sh("shot.sh", "%s/turn%d.png" % (out, n))
        for _ in range(6):                                       # tilted out
            for _ in range(5 if pf else 4):
                sw("tap", "Plumb" if pf else str(ids["plumb_bob_tilt"]), "150" if pf else "120")
                time.sleep(1.3)
            time.sleep(1)
            for _ in range(3 if pf else 1):
                sw("drain")
                time.sleep(1)
            if upto("mode_result", n * 2, 5) and upto("ball_start", n + 1, 15):
                return
            sw(launch)                                           # saved: it waits in the shooter lane again
            time.sleep(5 if pf else 3)
        say("NOT SEEN: the end of turn", n)
    launch = "launch" if pf else "plunge"
    try:
        say("rig", slot, "booting", label)
        r = sh("run_game.sh", bd)
        say("run_game", r.returncode, r.stdout.strip().split("\n")[-1])
        if r.returncode:
            return
        [(sw("coin"), time.sleep(0.4)) for _ in range(8)]
        for _ in range(8):                                       # a game that is still counting its coins takes no Start
            time.sleep(3)
            sw("tap", "start", "150")
            time.sleep(1)
            if "game: on" in text(log):
                break
        time.sleep(1)
        sw("tap", "start", "150")
        time.sleep(4)
        for n in (1, 2, 3):                                      # Ann, Bob, and Ann again
            turn(n)
        time.sleep(3)
    finally:
        over.set()
        srv.kill()
        open(out + "/modes.log", "w").write(rules())
        open(out + "/feed.log", "w").write(text(log))
        sh("killgame.sh")
        if pf:
            sh("stop.sh")
        shutil.rmtree(f, ignore_errors=True)
        subprocess.run(["bash", LOCK, "release", slot, WHO], capture_output=True)
        print("\n".join(ln[:160] for ln in text(out + "/modes.log").split("\n") if re.search("WON|LOST", ln))[-3000:])
        subprocess.run([sys.executable, W + "/scripts/proof_pad2750_server.py", "--check", out])
        say("PROOF DONE")


if __name__ == "__main__":
    if len(sys.argv) != 7:
        sys.exit(__doc__)
    main(*sys.argv[1:])
