"""proof_pad2467_pbstage.py <out> <label> <feed url> - PAD-2467: a Pinball Brothers title's examples and a live score feed
to <url>, staged into <out>/vm for proof_pad2467_pb.sh."""
import os
import sys

out, label, url = sys.argv[1:4]
os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF

CM.title_dir(label)
PF.save(label, True, url)
PF.save_live(label, True)
vm = os.path.abspath(os.path.join(out, "vm"))
os.makedirs(vm, exist_ok=True)
CM.stage(label, vm)
print(open(os.path.join(vm, "scorefeed.cfg"), encoding="utf-8").read())
