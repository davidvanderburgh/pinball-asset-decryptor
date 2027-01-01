"""PAD-2746 emulator proof on a Spooky pinHeck game: a changed Blocks mode goes into the program that is running.

    python scripts/rig_pad2746_ph.py <port label> <stock update> <out folder>

The emulator's own window program, headless and muted, started as the Modes tab starts it; a second mode with a variable
kept for the whole game shows that only the changed mode starts anew."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2392 as PP  # noqa: E402
from pinball_decryptor.core import block_watch as BW  # noqa: E402
from pinball_decryptor.core import live_blocks as LC  # noqa: E402


def write(folder, big, points, extra=0):
    """The watch proof's mode, each run 8 s long."""
    PP.write_mode(folder, "switch_20")
    path = os.path.join(folder, "watch_proof.blocks.json")
    with open(path, encoding="utf-8") as f:
        p = json.load(f)
    p["scripts"][1]["do"][0]["value"] = PP.num(big)
    do = p["scripts"][2]["do"]
    do[1]["then"][0]["points"] = PP.num(points)
    do += [{"op": "log", "text": "more %d" % n} for n in range(extra)]
    do.append({"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "count"}, "b": PP.num(8)},
               "then": [{"op": "end_mode"}], "else": []})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(p, f)


def main():
    label, stock, out = sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3])
    shutil.rmtree(out, ignore_errors=True)
    os.environ["PAD_SPOOKY_MODES_DIR"] = os.path.join(out, "modes")
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    from pinball_decryptor.webui.modes_blockwatch import SocketHelper
    from pinball_decryptor.webui.modes_livechange import LiveChangeMixin
    import base64
    folder = SM.title_dir(label, seed=False)
    write(folder, -7, 1000)
    PP.write_mode(folder, "switch_20", "name = Keeper\ntitle = KEEPER\nseconds = 0\npoints = 0\n", "keeper")
    with open(os.path.join(folder, "keeper.blocks.json"), "w", encoding="utf-8") as f:
        json.dump({"format": 1, "seconds": 0, "vars": [{"name": "kept", "reset": "game"}], "timers": [], "scripts": [
            {"hat": {"kind": "shot", "shot": "switch_21", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "shot", "shot": "switch_20", "when": "any"}, "do": [
                {"op": "change", "var": "kept", "by": PP.num(1)}]}]}, f)
    watch = BW.Watched()
    prg = SM.stage_try(label, os.path.join(out, "try"), stock, watch=watch)
    key = next(k for k in watch.modes if "watch" in k)
    other = next(k for k in watch.modes if "keeper" in k)
    make, build = LiveChangeMixin._change_prg(SM, label, stock)
    t0 = time.time()
    first = make(None, BW.Watched())
    print("  the modes compared in %.1f s" % (time.time() - t0), flush=True)
    script = "coin@14,start@15,%s," % ("launch@24:1.2" if label.startswith("jetsons") else "plunge@20")
    script += ",".join("20@%g" % (28 + 1.5 * n) for n in range(90))
    log = os.path.join(out, "window.log")
    game = subprocess.Popen([sys.executable, os.path.join(PP.ROOT, "tools", "pinheck_emu", "window.py"), stock, "--prg",
                             prg, "--mute", "--headless", "170", "--script", script], stdout=open(log, "w"),
                            stderr=subprocess.STDOUT)
    bad, seen, took, serial = ["it did not get to the end"], {key: {}, other: {}}, [], [0]

    def check(what, ok, more=""):
        print("%s  %s: %s  %s" % ("PASS" if ok else "FAIL", label, what, more), flush=True)
        if not ok:
            bad.append(what)

    def until(fn, s):
        end = time.time() + s
        while time.time() < end:
            if fn():
                return True
            time.sleep(0.02)
        return False

    def send():
        w = BW.Watched()
        now = make(None, w)
        why = LC.why(first, now)
        if why:
            return why
        serial[0] += 1
        h.stdin.write("live %s %d %s\n" % (key, serial[0], base64.b64encode(build(key, "")).decode("ascii")))
        h.stdin.flush()
        return ""

    def said(words, s=20):
        return until(lambda: any(t == (serial[0], words) for t in took), s)
    try:
        h = SocketHelper(prg + ".watch.port", watch.run)

        def read():
            for line in h.stdout:
                d = json.loads(line)
                if "took" in d:
                    took.append((d["serial"], d["said"]))
                elif d.get("mode") in seen:
                    seen[d["mode"]].update(d)
        threading.Thread(target=read, daemon=True).start()
        me = seen[key]
        big = lambda: (me.get("vars") or [0, 0])[1]                                               # noqa: E731
        kept = lambda: (seen[other].get("vars") or [0])[0]                                        # noqa: E731
        check("the mode starts", until(lambda: me.get("on") and big() == -7, 60), str(me)[:160])
        was = kept()
        write(folder, 42, 5000, extra=6)                # longer than what it replaces
        t0 = time.time()
        check("changed during a run", not send())
        check("it waits for the end of the run", said("wait"), "%.1f s" % (time.time() - t0))
        check("it is the old program until then", me.get("on") and big() == -7)
        check("it goes in when the run is over", said("ok"), "%.1f s" % (time.time() - t0))
        check("the next run has the new rules", until(lambda: me.get("on") and big() == 42, 20), str(me)[:160])
        check("the other mode's variable goes on", kept() >= was > 0, "%d, then %d" % (was, kept()))
        for n in range(10):
            write(folder, 100 + n, 7000 + 10 * n)
            send()
        check("ten changes in a row", said("ok", 30))
        check("the game has the last of them", until(lambda: me.get("on") and big() == 109, 20), str(me)[:160])
        text = PP.MODE.replace("seconds = 0", "seconds = 45")
        with open(os.path.join(folder, "watch_proof.mode"), "w", encoding="utf-8") as f:
            f.write(text)
        why = send()
        check("what only a fresh start can take says so", "name, time" in why, why)
        check("it is the same game all along", game.poll() is None)
        bad.pop(0)
    finally:
        game.kill()
        with open(log, encoding="utf-8", errors="replace") as f:
            print("".join(ln for ln in f if "PAD:" in ln or "Error" in ln or "FAIL" in ln)[:1500])
    print("ALL GOOD" if not bad else "FAILED: %s" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
