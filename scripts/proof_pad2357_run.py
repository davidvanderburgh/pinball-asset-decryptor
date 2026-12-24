"""Run proof_pad2357.sh for ap, dp and bof at the same time (Windows side); BOF_KEYS goes over in the environment only."""
import os, subprocess, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.webui.emulate_bof_core import title_keys
sh = "/mnt/" + REPO[0].lower() + REPO[2:].replace("\\", "/") + "/scripts/proof_pad2357.sh"
ps = []
for k in sys.argv[1:]:
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    cmd = ["wsl", "-u", "root", "env", "HOME=/home/david"]        # every watch.sh wants root
    if k == "bof":
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    ps.append((k, subprocess.Popen(cmd + ["bash", sh, k], env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
for k, p in ps:
    print(k, "rc", p.wait(), flush=True)
