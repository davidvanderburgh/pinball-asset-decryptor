"""proof_pad2690_pbstage.py <out> <label> <feed url> - PAD-2690: one 20 s mode, every handicap row at 0 and a live score feed
to <url>, staged into <out>/vm for proof_pad2690_pb.sh."""
import os
import sys

out, label, url = sys.argv[1:4]
os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF

d = CM.title_dir(label)
for n in os.listdir(d):
    if n.endswith(".mode"):
        os.remove(os.path.join(d, n))
with open(os.path.join(d, "1_alpha.mode"), "w", newline="\n") as f:
    f.write("name = ALPHA\ntitle = ALPHA\nstart = captive_ball\nshots = right_ramp_made\npoints = 1000\nseconds = 20\n")
with open(os.path.join(d, "title.cfg"), "a", newline="\n") as f:
    f.write("handicap = 0\nhandicap_ball_save = -5 -4 -1 5 10 20\n")
PF.save(label, True, url)
PF.save_live(label, True)
vm = os.path.abspath(os.path.join(out, "vm"))
os.makedirs(vm, exist_ok=True)
CM.stage(label, vm)
print(open(os.path.join(vm, "scorefeed.cfg"), encoding="utf-8").read())
