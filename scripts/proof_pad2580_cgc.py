#!/usr/bin/env python3
"""PAD-2580: the vote in a Twitch chat on a Chicago Gaming remake's rig (one slot, hidden, muted).

    proof_pad2580_cgc.py <build, as prepare.sh names it> <port label> <out dir> <server port> <rounds.json> [seconds]

The label's starter modes (tools/cgc_emu/modes/examples) are built as the Write builds them and loaded with the feed; one
ball is played with playfield switches tapped while the votes of <rounds.json> run (proof_pad2555_server.py).  NOMODES=1:
a card with the feed alone.  OFF_AT=<s>: the app goes away that long into the game.  Out: feed.log, modes.log, lamps.txt
(how many are lit, five times a second), film.bin (half-size frames: <I ms, I bytes> + zlib of RGB565).  The modes start by
the vote alone.  A label in PF...: Pulp Fiction, on tools/cgcpf_emu.  Ubuntu, as root."""
import json, os, random, re, shutil, struct, subprocess, sys, threading, time, zlib      # noqa: E401

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [W, os.path.join(W, "tools", "cgc_emu"), os.path.join(W, "tools", "cgc_emu", "modes")]
import glob                                                      # noqa: E402
import mkcgcmodes as MK                                          # noqa: E402
from cgcboard import PulpFiction, Wpc                                   # noqa: E402
from pinball_decryptor.plugins.cgc import mods as M              # noqa: E402

T, WHO = os.path.join(W, "tools", "cgc_emu"), "PAD-2580-cgc"
LOCK = os.path.join(W, "tools", "spike2_emu", "riglock.sh")
MM_LIBS = "/var/tmp/pad_cgc/cache/MedievalMadness*"               # the oldest of the five systems: its libraries do for all
NOT_PLAY = re.compile(r"TROUGH|TILT|START|COIN|OUTLANE|OUT LANE|SHOOTER|LAUNCH|PLUNGE|ALWAYS|NOT USED|UNUSED|DOOR|TICKET"
                      r"|BUY|FLIP|BUTTON|DRAIN|RIGHT_RETURN|LEFT_RETURN|RETURN|PLUMB|SERVICE|ENTER|ESCAPE|JAM|EOS", re.I)


def say(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def build_modes(build, label, out):
    gen = os.path.join(out, "src")
    modes = os.path.join(out, "modes")
    shutil.copytree(os.path.join(T, "modes", "examples", label), modes)
    for p in glob.glob(modes + "/*.mode"):
        text = re.sub(r"(?m)^start_count = .*", "start_count = 99", open(p).read())
        open(p, "w").write(re.sub(r"(?m)^seconds = .*", "seconds = 12", text))
    MK.write_lib(modes, MK.load_port(label), gen)
    compat = os.path.join(out, "compat.c")
    with open(compat, "w") as f:
        f.write(M.COMPAT_SOURCE)
    libs = []
    for n in M.LINK_LIBS:
        libs.append(next(p for p in (os.path.join(build, "sysroot", d, n) for d in ("lib", "lib/arm-linux-gnueabihf"))
                         if os.path.exists(p)))
    lib = os.path.join(out, "pad_rules.so")
    r = subprocess.run(["sh", "-c", M.compile_command(M.CROSS_CC, lib, [gen + "/pad_rules.c", compat], [gen + "/include"],
                                                      libs)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-3000:])
    return lib


def main(build, label, out, port, rounds, secs=200):
    pf = label.startswith("PF")
    root, tools = ("/var/tmp/pad_cgcpf", os.path.join(W, "tools", "cgcpf_emu")) if pf else ("/var/tmp/pad_cgc", T)
    build = os.path.join(root, "cache", build)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    lib = None if os.environ.get("NOMODES") else build_modes(glob.glob(MM_LIBS)[0] if pf else build, label, out)
    slot = None
    while not slot:
        r = subprocess.run(["bash", LOCK, "take", "--any", WHO, "votes %s" % label], capture_output=True, text=True)
        slot = (re.findall(r"^slot=(\d+)", r.stdout, re.M) or [None])[0]
        slot or time.sleep(10)
    if slot == "0":
        sys.exit("slot 0 is not for proofs")
    over = threading.Event()

    def keep():
        while not over.wait(50):
            subprocess.run(["bash", LOCK, "use", slot, WHO, "votes %s" % label], capture_output=True)
    threading.Thread(target=keep, daemon=True).start()
    f = "%s/vote%s" % (root, slot)
    shutil.rmtree(f, ignore_errors=True)
    os.makedirs(f)
    os.environ.update(PAD_SLOT=slot, PAD_LABEL="PAD-2580", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_MODS=f, PAD_FEED_DIR=f,
                      PAD_FEED_LOG=f + "/log")
    log = "%s/rig%s/io/feed.log" % (root, slot) if pf else f + "/log"
    with open(f + "/scorefeed.cfg", "w") as c:
        c.write("feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n" % (port, label))
    shutil.copy(T + "/cgc_feed.so", f)
    if lib:
        shutil.copy(lib, f)
    subprocess.run(["chmod", "-R", "a+rwX", f])
    srv = subprocess.Popen([sys.executable, W + "/scripts/proof_pad2555_server.py", port, out + "/server", rounds],
                           stdout=open(out + "/server.out", "w"), stderr=subprocess.STDOUT)

    def sh(name, *a):
        return subprocess.run(["bash", tools + "/" + name, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def sw(*a):
        return subprocess.run([sys.executable, tools + "/sw.py", *a], capture_output=True, text=True).stdout
    try:
        say("rig", slot, "booting", label)
        r = sh("run_game.sh", build)
        say("run_game", r.returncode, r.stdout.strip().split("\n")[-1])
        if r.returncode:
            return
        rig = root + "/rig" + slot
        t0 = time.time()

        def film():
            if pf:
                sys.path.insert(0, tools)
                from shot import read_frames
            else:
                from cgcshot import read_front
            with open(out + "/film.bin", "wb") as o:
                while not over.wait(0.03):
                    try:
                        if pf:
                            w, h, pitch, _b, _n, data = read_frames(rig + "/io/fb.bin")
                        else:
                            w, h, pitch, _n, data = read_front(rig + "/fb")
                    except (OSError, SystemExit, struct.error):
                        continue
                    small = b"".join(memoryview(data)[y * pitch:y * pitch + w * 2].cast("H")[::2].tobytes()
                                     for y in range(0, h, 2))
                    z = zlib.compress(small, 1)
                    o.write(struct.pack("<II", int((time.time() - t0) * 1000), len(z)) + z)

        def lamps():
            board = None if pf else Wpc(rig)
            with open(out + "/lamps.txt", "w") as o:
                while not over.wait(0.2):
                    try:
                        raw = json.load(open(rig + "/seen.json")).get("lamps", "") if pf else board.raw().get("lamps", "")
                    except (OSError, ValueError):
                        continue
                    o.write("%.1f %d %s\n" % (time.time() - t0, bin(int(raw or "0", 16)).count("1"), raw))
                    o.flush()
        threading.Thread(target=film, daemon=True).start()
        threading.Thread(target=lamps, daemon=True).start()
        if pf:
            listed = re.findall(r"^\s*(\d+)\s+(.+?)(?:\s{2,}.*)?$", sw("list"), re.M)
            table = dict(listed)
        else:
            table = json.load(open(build + "/names.json"))["switches"]
        play = [k for k, v in table.items() if str(k).isdigit() and not NOT_PLAY.search(str(v))]
        say("switches to tap", len(play))
        [(sw("coin"), time.sleep(0.3)) for _ in range(4)]
        for _ in range(8):                                       # a game that is still counting its coins takes no Start
            time.sleep(3)
            sw("tap", "start", "150")
            time.sleep(1)
            if os.path.exists(log) and "game: on" in open(log, errors="replace").read():
                break
        time.sleep(4)
        sw("launch" if pf else "plunge")
        t1, off = time.time(), float(os.environ.get("OFF_AT", 0))
        while time.time() - t1 < float(secs):
            if off and srv.poll() is None and time.time() - t1 > off:
                srv.kill()
                say("the app is gone")
            sw("tap", str(random.choice(play)), "60")
            time.sleep(1.2)
        for _ in range(3):
            sw("drain")
            time.sleep(8)
    finally:
        over.set()
        time.sleep(0.3)
        srv.kill()
        subprocess.run("cp %s %s/feed.log; cat $(find %s/ -path '*pad_vm/rules.log') > %s/modes.log" % (log, out, root + "/rig" + slot, out),
                       shell=True, capture_output=True)
        sh("killgame.sh")
        if pf:
            sh("stop.sh")
        shutil.rmtree(f, ignore_errors=True)
        subprocess.run(["bash", LOCK, "release", slot, WHO], capture_output=True)
        print(subprocess.run("grep -a 'chat:' %s/feed.log | cut -c1-150 | tail -n 60" % out, shell=True,
                             capture_output=True, text=True).stdout)
        say("PROOF DONE")


if __name__ == "__main__":
    if len(sys.argv) < 6:
        sys.exit(__doc__)
    main(*sys.argv[1:])
