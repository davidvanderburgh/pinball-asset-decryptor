"""PAD-2164: add ``timer_lock`` (the game's timer_lock_count, found by code shape) to the Pinball Brothers port
reports made before it, without remaking them. Each <pinprog> is matched to its port by size and hash.

    python3 scripts/pad2164_port_timer_lock.py <pinprog>...
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
import mkpbmodes as P      # noqa: E402

PORTS = os.path.join(ROOT, "tools", "pb_modes", "ports")


def main(progs):
    ports = {}
    for f in sorted(glob.glob(os.path.join(PORTS, "*.json"))):
        with open(f, encoding="utf-8") as fh:
            p = json.load(fh)
        ports.setdefault((p["prog_size"], p["prog_fnv"]), []).append((f, p))   # Alien 4.1 and 4.1.1 share one
    seen = set()
    for path in progs:
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if data[:4] != b"\x7fELF":
            continue
        key = (len(data), "%016x" % P.fnv64(data))
        if key not in ports or key in seen:
            continue
        seen.add(key)
        for f, p in ports[key]:
            _add(f, p, data, path)
    for key, fps in ports.items():
        if key not in seen:
            for f, _ in fps:
                print("%s: its program was not given" % os.path.basename(f))


def _add(f, p, data, path):
    addr = {k: int(v, 16) for k, v in p["addr"].items() if isinstance(v, str)}
    P._idle_places(P.Prog(data), addr)
    got = addr.get("timer_lock")
    print("%s: %s (%s)" % (os.path.basename(f), "timer_lock %x" % got if got else "no timer_lock", path))
    if not got:
        return
    p["addr"]["timer_lock"] = "%x" % got
    p["addr"] = dict(sorted(p["addr"].items()))
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(p, fh, indent=1)
        fh.write("\n")


if __name__ == "__main__":
    main(sys.argv[1:])
