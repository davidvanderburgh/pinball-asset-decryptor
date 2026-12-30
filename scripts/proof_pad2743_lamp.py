"""PAD-2743 proof helper (run in the JJP rig): the colour the light bus gives one lamp channel, a CSV line a change.

    python3 proof_pad2743_lamp.py <tools/jjp_emu> <channel> <out.csv> [seconds]
"""
import sys
import time

sys.path.insert(0, sys.argv[1])
import jjpsw  # noqa: E402

chan, out, secs = int(sys.argv[2]), sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 600
page, at = 0x80 + (chan - 1) // 21, (chan - 1) % 21 * 3
end, last = time.time() + secs, None
shm = jjpsw.SwitchShm()
with open(out, "w") as f:
    while time.time() < end:
        got = {k: bytes(v[at:at + 3]) for k, v in shm.led_pages().items() if k[1] == page}
        if got != last:
            f.write("%.3f %s\n" % (time.clock_gettime(time.CLOCK_MONOTONIC),
                                   " ".join("%s:%s" % (k[0], v.hex()) for k, v in sorted(got.items()))))
            f.flush()
            last = got
        time.sleep(0.02)
