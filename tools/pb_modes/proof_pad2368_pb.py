#!/usr/bin/env python3
"""proof_pad2368_pb.py <port label> <out dir> <file or build>... - PAD-2368's proof on a Pinball Brothers game
(PAD-Runtime, as root, PAD_SLOT and PAD_LABEL set), hidden and muted.

Run 1: a .stock file with points_x = 2 for each of the game's own modes; a game is started and every switch the port
can take away from a mode is hit, twice round.  For each hit: what PAD logged, and what the player's score in the game's memory
really rose by.  Run 2: the same with shots_off for the shots that scored in run 1: those must go by.
Predator: the build in the rig's cache; the others: the .upd / .iso files prepare.sh takes, in order."""
import json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkpbmodes as mk

label, out, files = sys.argv[1], sys.argv[2], sys.argv[3:]
port = mk.load_port(label)
slot = os.environ["PAD_SLOT"]
fast = label.startswith("predator")
T = os.path.join(HERE, "..", "pb_emu" if fast else "pbio_emu")
rig = "/var/tmp/%s/rig%s" % ("pad_pb" if fast else "pad_pbio", slot)
ids, stock = port["switch_ids"], port["stock"]
COIN, NCOIN, START = (5, 5, 10) if fast else (ids["coin_1"], 8, ids["start_button"])
os.environ["PAD_VISIBLE"] = "0"
os.environ["PAD_AUDIO"] = "0"


def ctl(*a):
    return subprocess.run(["bash", T + "/ctl.sh"] + [str(x) for x in a], capture_output=True, text=True).stdout


def shooter():
    return re.search(r"['\"]shooter['\"]: (1|[Tt]rue)", ctl("state"))


def game():
    """The game's process and where its program is loaded: the one with the port's program and our rig's runtime."""
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            env = open("/proc/%s/environ" % p, "rb").read()
            maps = open("/proc/%s/maps" % p).read()
        except OSError:
            continue
        if rig.encode() in env and "pinprog" in maps and "padvm_pbio" in maps:
            lo = min(int(ln.split("-")[0], 16) for ln in maps.splitlines() if "pinprog" in ln)
            return p, 0 if lo == 0x400000 else lo
    raise SystemExit("FAIL %s: the game is not running" % label)


def play(name, stocks):
    d, vm = "%s/%s/modes" % (out, name), "%s/%s/vm" % (out, name)
    shutil.rmtree("%s/%s" % (out, name), ignore_errors=True)
    os.makedirs(d), os.makedirs(vm)
    for m, text in stocks.items():
        with open("%s/%s.stock" % (d, m), "w") as f:
            f.write("mode = %s\n%s" % (m, text))
    bad = mk.check(d, port)[1]
    if bad:
        raise SystemExit("FAIL %s: %s" % (label, bad[:3]))
    mk.build_cfg(d, port, vm)
    cmd = ["bash", T + ("/run_game.sh" if fast else "/watch.sh")] + files
    with open("%s/%s/launch.log" % (out, name), "w") as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, env=dict(os.environ, PADVM_DIR=vm))
    log = rig + "/vm/padvm.log"
    time.sleep(3)
    pid, base = game()
    print("%s %s: pid %s" % (label, name, pid))
    print("".join("   " + ln for ln in open(log, errors="replace") if "STOCK" in ln or "modes:" in ln)[:900])
    bps, at = port.get("score_bytes") or port.get("bps") or 5, base + int(port["addr"]["scores"], 16)

    def score():
        with open("/proc/%s/mem" % pid, "rb", 0) as f:
            f.seek(at)
            return int(f.read(bps).hex())

    for _ in range(NCOIN):
        ctl("tap", COIN)
        time.sleep(1.2)
    ctl("tap", START)
    for _ in range(60):
        if shooter():
            break
        time.sleep(1)
    else:
        raise SystemExit("FAIL %s: no ball came to the shooter lane" % label)
    time.sleep(1.5)
    ctl("plunge")
    time.sleep(3)
    hits = []
    sws = sorted({s for m in stock["modes"].values() for s in m.get("shots_off") or ()}, key=lambda s: ids[s])
    pos = len(open(log, errors="replace").read())
    for go in (1, 2):
        for s in sws:
            was = score()
            ctl("tap", ids[s])
            time.sleep(0.7)
            got = score() - was
            text = open(log, errors="replace").read()
            new, pos = text[pos:], len(text)
            aw = [(m, int(n), int(g)) for m, n, g in re.findall(r"STOCK (\S+): award (\d+) \(the game's (\d+)\)", new)]
            by = re.findall(r"STOCK (\S+): (\S+) goes by it", new)
            hits.append({"switch": s, "rose": got, "awards": aw, "by": by})
            if shooter():
                ctl("plunge")
                time.sleep(2)
        subprocess.run(["bash", T + "/shot.sh", "%s/%s_%d.png" % (out, name, go), "main"], capture_output=True)
    shutil.copy(log, "%s/%s/padvm.log" % (out, name))
    alive = os.path.exists("/proc/%s" % pid)
    with open("%s/%s/hits.json" % (out, name), "w") as f:
        json.dump(hits, f, indent=1)
    print("%s %s: %d hits, final score %d, game %s" % (label, name, len(hits), score() if alive else -1,
                                                       "still running" if alive else "GONE - FAIL"))
    return hits


def main():
    can = stock["modes"]
    pts = [m for m in can if can[m].get("points")][:32]
    h = play("points", {m: "points_x = 2\n" for m in pts})
    hit = [x for x in h if x["awards"]]
    exact = [x for x in hit if x["rose"] == sum(a[1] for a in x["awards"])]
    print("%s points: %d hits scored through a changed mode (%s); in %d the score rose by exactly the changed awards" % (
        label, len(hit), ", ".join(sorted({a[0] for x in hit for a in x["awards"]})), len(exact)))
    for x in [x for x in hit if x not in exact][:12]:
        print("   other:", x["switch"], "rose", x["rose"], x["awards"])
    print("   wrong sums:", [a for x in hit for a in x["awards"] if a[1] != 2 * a[2]][:5])
    off = {}
    for x in hit:
        for m, _n, _g in x["awards"]:
            if x["switch"] in (can[m].get("shots_off") or ()):
                off.setdefault(m, set()).add(x["switch"])
    if not off:
        raise SystemExit("FAIL %s: no scoring shot to take away" % label)
    print("   to take away:", {m: sorted(s) for m, s in off.items()})
    h2 = play("shots", {m: "points_x = 2\nshots_off = %s\n" % ", ".join(sorted(off[m])) if m in off else "points_x = 2\n"
                        for m in pts})
    left = sorted({(a[0], x["switch"]) for x in h2 for a in x["awards"] if x["switch"] in off.get(a[0], ())})
    by = sorted({tuple(b) for x in h2 for b in x["by"]})
    print("%s shots: %d went by, of %d taken away: %s" % (label, len(by), sum(map(len, off.values())), by))
    print("%s shots: %s" % (label, "FAIL still scored: %s" % left if left else "none of them scored in its mode any more"))


main()
