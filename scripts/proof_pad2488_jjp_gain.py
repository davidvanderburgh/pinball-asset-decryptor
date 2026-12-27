"""PAD-2488: the gain Allegro's master mixer really has in a running JJP game, against the volume it should play.

    python3 proof_pad2488_jjp_gain.py <pid> <jjpmodes.so> <volume, of 50>

qh_mixer (our static) says which mixer object the game plays into its voice; its gain is a float in that object.  The
game sets (volume / 50)^4.  Looks for 3 seconds: a dynamic effect may move it for a moment."""
import struct
import subprocess
import sys
import time

pid, so, vol = int(sys.argv[1]), sys.argv[2], float(sys.argv[3])
off = {}
for line in subprocess.run(["nm", so], capture_output=True, text=True).stdout.splitlines():
    f = line.split()
    if len(f) == 3 and f[2] in ("qh_mixer", "qh_asked"):
        off[f[2]] = int(f[0], 16)
base = min(int(l.split("-")[0], 16) for l in open("/proc/%d/maps" % pid) if "jjpmodes" in l and ".so" in l)
mem = open("/proc/%d/mem" % pid, "rb", buffering=0)


def rd(a, n):
    mem.seek(a)
    return mem.read(n)


want = (vol / 50) ** 4
mixer, = struct.unpack("<Q", rd(base + off["qh_mixer"], 8))
if not mixer:
    sys.exit("no mixer seen")
hits = 0
for _ in range(30):
    asked, = struct.unpack("<f", rd(base + off["qh_asked"], 4))
    here = [i * 4 for i, x in enumerate(struct.unpack("<64f", rd(mixer, 256))) if abs(x - want) < 1e-5]
    hits += bool(here)
    time.sleep(.1)
print("Allegro's mixer plays volume %g (gain %.5f) in %d of 30 looks; the game asks for volume %.1f"
      % (vol, want, hits, 50 * max(asked, 0) ** .25))
sys.exit(0 if hits >= 25 else 1)
