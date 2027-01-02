"""PAD-2844: the shooter lane's switch and the battle's log lines on one clock.

    cd tools/spike2_emu && python3 <this> <rig root> <out file> <seconds>     (in the slot's environment, as root)

Every change of the lane switch and of the trough's count, and every mode.log line that says battle:, trough:, ball save:,
challenge: or shooter lane:, with the seconds since the watch began. tests and the proof read it back with *lane_spans*.
"""
import os
import re
import sys
import time

SAID = re.compile(r"battle:|trough:|ball save|challenge:|shooter lane|drain them all|ball end|extra ball")


def watch(root, out, secs):
    sys.path.insert(0, os.getcwd())
    import ballfeed
    import padsw
    f = ballfeed.Feeder()
    while not f.usable():
        time.sleep(1)
        f = ballfeed.Feeder()
    m = padsw.open_block()
    log, pos, t0, last = os.path.join(root, "dump", "mode.log"), 0, time.time(), None
    pos = os.path.getsize(log) if os.path.exists(log) else 0
    with open(out, "w", encoding="utf-8") as o:
        while time.time() - t0 < secs:
            mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            now = (int(bool(mrg[f.lane])), f.trough.count(mrg))
            if now != last:
                o.write("%8.2f LANE %d TROUGH %d\n" % ((time.time() - t0,) + now))
                last = now
            if os.path.exists(log) and os.path.getsize(log) > pos:
                with open(log, "rb") as g:
                    g.seek(pos)
                    new = g.read()
                new = new[:new.rfind(b"\n") + 1]
                pos += len(new)
                for ln in new.decode("utf-8", "replace").splitlines():
                    if SAID.search(ln):
                        o.write("%8.2f LOG %s\n" % (time.time() - t0, ln.strip()))
            o.flush()
            time.sleep(0.02)


def lane_spans(text, begin, end):
    """Seconds each ball sat in the lane between every log line matching *begin* and the next one matching *end*:
    [(the line, seconds in the lane, seconds of the span)]"""
    out, lane, at, span = [], 0, 0.0, None
    for ln in text.splitlines():
        m = re.match(r"\s*([\d.]+) (LANE (\d)|LOG (.*))", ln)
        if not m:
            continue
        t = float(m.group(1))
        if span and lane:
            span[2] += t - at
        at = t
        if m.group(3):
            lane = int(m.group(3))
        elif span and re.search(end, m.group(4)):
            out.append((span[0], round(span[2], 2), round(t - span[1], 2)))
            span = None
        if m.group(4) and not span and re.search(begin, m.group(4)):
            span = [m.group(4), t, 0.0]
    return out


if __name__ == "__main__":
    watch(sys.argv[1], sys.argv[2], float(sys.argv[3]))
