"""PAD-2037 proof, step 1 (Windows): video modes started by custom modes, built through the app's own Check and
update writer.

    python tools/pb_modes/proof_pb_video_modes.py <repo> [label] [out dir] [scratch home]

Queen: "Win It" (a mash game won when time is up) at the left VUK and "Lose It" (lost when time is up) at the right
VUK; another title: "Win It" at its first ball holder. Each is worth 1000 to start and 50000 when complete. The
built files go to <out dir> (default vmd beside the scratch home); step 2 is proof_pb_video_modes.sh."""
import os, shutil, sys
HERE = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else os.path.join(os.environ.get("TEMP", "/tmp"), "pad2037_proof")
os.environ["PAD_PB_MODES_DIR"] = os.path.join(HERE, "home")
shutil.rmtree(os.path.join(HERE, "home"), ignore_errors=True)
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.plugins.pb import custom_modes as PM, video_modes as PV
from pinball_decryptor.core.video_mode import document as D
L = sys.argv[2] if len(sys.argv) > 2 else "queen-2.1G"
VMD = sys.argv[3] if len(sys.argv) > 3 else "vmd"
def make(title, kind_win, start):
    slug, fn = PV.new_video_mode(L, title, kind="mash")
    p = PV.doc_path(L, slug); doc = D.load(p)
    ph = doc["phases"][0]; ph["length_s"] = 8
    if kind_win:
        ph["win"], ph["lose"] = [{"when": "time_up"}], []
    D.save(p, doc)
    m = PM.read_mode(L, fn); m["start"] = start; m["points"] = "1000"; m["complete_points"] = "50000"
    PM.write_mode(L, fn, m)
    return slug
if L.startswith("queen"):
    a = make("Win It", True, "left_vuk"); b = make("Lose It", False, "right_vuk")
else:
    a = make("Win It", True, PV.holder_switches(L)[0])
modes, problems = PM.check(L)
print("check:", len(modes), "modes", problems)
out = VMD if os.path.isabs(VMD) else os.path.join(HERE, VMD); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
cfg, _ = PM.mk().build_cfg(PM.title_dir(L), PM.load_port(L), out)
print(sorted(os.listdir(out)))
print(open(cfg).read())
