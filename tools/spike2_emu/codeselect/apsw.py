# apsw.py - the menu's buttons on an American Pinball machine (PAD-2374).
#
#   <the game's own python> apsw.py L=SD0 R=SD1 S=SD8
#
# Reads the P-ROC through the pinproc module the game itself uses, so it runs on that game's Python (2 and 3 alike),
# and prints what dpselect --input pipe reads: `ready`, `sw L 1`, `sw L 0`, `wait <why>`.  Ends when the menu does.
from __future__ import print_function
import re
import sys
import time


def out(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def number(name):
    m = re.search(r"([0-9]+)$", name)
    return int(m.group(1)) if m else None


def closed(state):
    return state in (1, 3)      # closed, debounced or not (P-ROC's event types)


def main(argv):
    want = [(a.split("=", 1)[0], number(a)) for a in argv if "=" in a]
    want = [(k, n) for k, n in want if n is not None]
    proc, said, last = None, False, {}
    while True:
        try:
            if proc is None:
                import pinproc
                proc = pinproc.PinPROC(pinproc.normalize_machine_type("pdb"))
            states = proc.switch_get_states()
        except Exception as e:
            proc = None
            if not said:
                said = True
                out("wait no board: %s" % str(e).replace("\n", " ")[:100])
            time.sleep(1)
            continue
        if not last:
            out("ready")
            # a button held while the machine starts is not a press
            last = dict((k, closed(states[n]) if n < len(states) else False) for k, n in want)
        for k, n in want:
            now = closed(states[n]) if n < len(states) else False
            if now != last[k]:
                last[k] = now
                out("sw %s %d" % (k, now))
        time.sleep(0.02)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (IOError, OSError, KeyboardInterrupt):
        pass                    # the menu has gone
