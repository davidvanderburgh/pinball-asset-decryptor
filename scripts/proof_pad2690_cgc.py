#!/usr/bin/env python3
"""PAD-2690: two players whose saved names bring +2 and -2 on a Chicago Gaming remake's rig (one slot, hidden, muted), the
operator's rows at 0, then the names cleared.

    proof_pad2690_cgc.py <build, as prepare.sh names it> <port label> <out dir> <server port> <start switch> <shot switch>

One 20 s mode ALPHA is built into a rules library as the Write builds it and loaded with the shipped feed. A label in
PF...: Pulp Fiction, on tools/cgcpf_emu. Ubuntu, as root."""
import glob, json, os, re, shutil, subprocess, sys, threading, time      # noqa: E401

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2580_cgc as P                                    # noqa: E402

W, T, LOCK, MK, M = P.W, P.T, P.LOCK, P.MK, P.M
WHO = "PAD-2690-cgc"
say = P.say


def build(build_dir, label, out, start, shot):
    """proof_pad2580_cgc.build_modes with this ticket's one mode in place of the label's starter modes."""
    copy = shutil.copytree

    def one_mode(src, dst, *a, **k):
        r = copy(src, dst, *a, **k)
        for p in glob.glob(dst + "/*.mode"):
            os.remove(p)
        with open(dst + "/1_alpha.mode", "w") as f:
            f.write("name = ALPHA\ntitle = ALPHA\nstart = %s\nshots = %s\npoints = 1000\nseconds = 20\n" % (start, shot))
        with open(dst + "/title.cfg", "a") as f:
            f.write("handicap = 0\n")
        return r
    keep = P.re.sub
    shutil.copytree = one_mode
    P.re = type("NoSub", (), {"sub": staticmethod(lambda a, b, text: text)})       # 2580 shortens its modes to 12 s
    try:
        return P.build_modes(build_dir, label, out)
    finally:
        shutil.copytree, P.re = copy, re
        assert re.sub is keep


def main(name, label, out, port, start, shot):
    pf = label.startswith("PF")
    root, tools = ("/var/tmp/pad_cgcpf", os.path.join(W, "tools", "cgcpf_emu")) if pf else ("/var/tmp/pad_cgc", T)
    bd = os.path.join(root, "cache", name)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    lib = build(glob.glob(P.MM_LIBS)[0] if pf else bd, label, out, start, shot)
    ids = MK.load_port(label)["switch_ids"]
    slot = None
    while not slot:
        r = subprocess.run(["bash", LOCK, "take", "--any", WHO, "handicaps %s" % label], capture_output=True, text=True)
        slot = (re.findall(r"^slot=(\d+)", r.stdout, re.M) or [None])[0]
        slot or time.sleep(10)
    if slot == "0":
        subprocess.run(["bash", LOCK, "release", slot, WHO])
        sys.exit("slot 0 is not for proofs")
    over = threading.Event()

    def keep():
        while not over.wait(50):
            subprocess.run(["bash", LOCK, "use", slot, WHO, "handicaps %s" % label], capture_output=True)
    threading.Thread(target=keep, daemon=True).start()
    f, rig = "%s/named%s" % (root, slot), root + "/rig" + slot
    shutil.rmtree(f, ignore_errors=True)
    os.makedirs(f)
    os.environ.update(PAD_SLOT=slot, PAD_LABEL="PAD-2690", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_MODS=f, PAD_FEED_DIR=f,
                      PAD_FEED_LOG=f + "/log")
    log = rig + "/io/feed.log" if pf else f + "/log"
    with open(f + "/scorefeed.cfg", "w") as c:
        c.write("feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (port, label))
    shutil.copy(T + "/cgc_feed.so", f)
    shutil.copy(lib, f)
    subprocess.run(["chmod", "-R", "a+rwX", f])
    srv = subprocess.Popen([sys.executable, W + "/scripts/proof_pad2655_server.py", port, out],
                           stdout=open(out + "/server.out", "w"), stderr=subprocess.STDOUT)

    def sh(n, *a):
        return subprocess.run(["bash", tools + "/" + n, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def sw(*a):
        return subprocess.run([sys.executable, tools + "/sw.py", *a], capture_output=True, text=True).stdout

    def phone(*a):
        r = subprocess.run([sys.executable, W + "/scripts/proof_pad2655_phone.py", port, *a], capture_output=True, text=True)
        say("phone:", (r.stdout or r.stderr[-300:]).strip().replace("\n", " | "))

    def text(p):
        try:
            return open(p, errors="replace").read()
        except OSError:
            return ""

    def rules():
        return "".join(text(p) for p in glob.glob(rig + "/**/pad_vm/rules.log", recursive=True))

    def alpha(who):
        n = len(re.findall("ALPHA", rules()))
        for _ in range(4):
            sw("tap", str(ids[start]), "80")
            time.sleep(2)
            if len(re.findall("ALPHA", rules())) > n:
                break
        sh("shot.sh", "%s/%s.png" % (out, who))
        say(who, "|", " | ".join(rules().strip().split("\n")[-3:])[-400:])

    def ball_over(pattern):
        n = len(re.findall(pattern, rules()))
        for _ in range(6):
            for _ in range(5 if pf else 4):
                sw("tap", "Plumb" if pf else str(ids["plumb_bob_tilt"]), "150" if pf else "120")
                time.sleep(1.3)
            time.sleep(1)
            for _ in range(3 if pf else 1):
                sw("drain")
                time.sleep(1)
            time.sleep(12 if pf else 7)
            if len(re.findall(pattern, rules())) > n:
                return
            sw(launch)                                           # saved: it waits in the shooter lane again
            time.sleep(5 if pf else 3)
        say("NOT SEEN:", pattern)
    launch = "launch" if pf else "plunge"
    try:
        say("rig", slot, "booting", label)
        r = sh("run_game.sh", bd)
        say("run_game", r.returncode, r.stdout.strip().split("\n")[-1])
        if r.returncode:
            return
        phone("Ann:2", "Bob:-2")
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
        sw(launch)
        time.sleep(4)
        alpha("ann")
        ball_over("ball 1, player 2")
        sw(launch)
        time.sleep(4)
        alpha("bob")
        phone()
        ball_over("ball [12], player 1")
        sw(launch)
        time.sleep(4)
        alpha("none")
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
        print("\n".join(ln[:200] for ln in text(out + "/feed.log").split("\n") if re.search("names:|with the name|handicap", ln)))
        print(text(out + "/modes.log")[-2500:])
        say("PROOF DONE")


if __name__ == "__main__":
    if len(sys.argv) != 7:
        sys.exit(__doc__)
    main(*sys.argv[1:])
