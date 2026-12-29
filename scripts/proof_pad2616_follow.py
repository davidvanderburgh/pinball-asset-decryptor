"""PAD-2616: what the app's drawn room hears from an emulated run, with the wall clock before each line.

    python3 proof_pad2616_follow.py <out file> <command that follows the rig...>        (until it is ended)
    python3 proof_pad2616_follow.py --compare <room file> <light.jsonl>

The second sets it beside the light of the same run (tests/wled_stand_in.py): each change of the light has to have its moment."""
import json
import signal
import subprocess
import sys
import time

#: what each look of core/room_lights.py's defaults is told a WLED light as: (brightness, effect)
IS = {(64, 0): "playing", (64, 9): "playing", (178, 2): "multiball", (179, 2): "multiball", (255, 0): "jackpot", (102, 0): "tilt"}


def follow(out, cmd):
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    signal.signal(signal.SIGTERM, lambda *_a: p.stdin.close())
    with open(out, "w", buffering=1) as f:
        for ln in p.stdout:
            f.write("%.3f %s" % (time.time(), ln))


def compare(room, light):
    said = [(float(ln.split(" ", 1)[0]), ln.split(" ", 1)[1].strip()) for ln in open(room) if " now " in ln]
    first = [ln.split(" ", 1)[1].strip() for ln in open(room)][:3]
    rows, bad, was = [], 0, None
    for d in map(json.loads, open(light)):
        body = d.get("body") or d.get("sent") or {}
        if "seg" not in body:
            continue
        look = IS.get((body.get("bri"), body["seg"][0].get("fx")), "the light's own")
        playing = mb = False
        for t, what in said:                                # the state the room is in at that time
            if t > d["at"] + 0.3:
                break
            playing = {"now playing": True, "now over": False}.get(what, playing)
            mb = {"now multiball on": True, "now multiball off": False, "now over": False}.get(what, mb)
        if look in ("jackpot", "tilt"):
            near = [t - d["at"] for t, what in said if what == "now " + look and abs(t - d["at"]) < 1]
            ok, how = bool(near), "%+.2f s" % min(near, key=abs) if near else "never said"
        else:
            ok = {"playing": playing and not mb, "multiball": playing and mb, "the light's own": not playing}[look]
            how = "agrees" if ok else "the room is at playing=%s multiball=%s" % (playing, mb)
        bad += not ok
        if look != was or not ok:
            rows.append("%s %-16s %s" % (time.strftime("%H:%M:%S", time.localtime(d["at"])), look, how))
        was = look
    print("%s  ...  %d moment(s) said, %d change(s) of the light shown below, %d without its moment" % (first, len(said), len(rows), bad))
    print("\n".join(rows))
    return bad


if __name__ == "__main__":
    if sys.argv[1] == "--compare":
        sys.exit(1 if compare(*sys.argv[2:4]) else 0)
    follow(sys.argv[1], sys.argv[2:])
