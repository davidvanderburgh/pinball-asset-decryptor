"""proof_pad2745_pb.py <out> <label> - PAD-2745: the folder a Write packs with Practice ticked and no custom mode
(core/staged_modes.pack_folder), staged as a Write does into <out>/vm for proof_pad2745_pb.sh."""
import os
import sys

out, label = os.path.abspath(sys.argv[1]), sys.argv[2]
os.environ["PAD_PB_MODES_DIR"] = os.path.join(out, "modes")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import staged_modes
from pinball_decryptor.plugins.pb import custom_modes as CM

with open(os.path.join(CM.title_dir(label), "title.cfg"), "a", encoding="utf-8", newline="\n") as f:
    f.write("\npractice = on\n")
packed = staged_modes.pack_folder(CM, label, os.path.join(out, "scratch"))
print("a Write says:", staged_modes.carries(CM, label), "- packs", sorted(os.listdir(packed)))
vm = os.path.join(out, "vm")
os.makedirs(vm, exist_ok=True)
os.environ["PAD_PB_MODES_DIR"] = os.path.dirname(packed)
CM.stage(label, vm)
with open(os.path.join(vm, "padmodes.cfg"), encoding="utf-8") as f:
    print("".join(ln for ln in f if ln.startswith(("#", "practice", "prgame", "pbuttons"))))
