"""Run proof_pad2580_godot.sh for the named games, one after another (Windows side); BOF_KEYS goes over in the environment only.

    python scripts/proof_pad2580_godot_run.py <out dir> <feed port> looney|labyrinth|dune|winchester|bonjovi[:short|:end] [...]"""
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def wsl(p):
    p = os.path.abspath(p)
    return "/mnt/" + p[0].lower() + p[2:].replace("\\", "/")


out, port = sys.argv[1], int(sys.argv[2])
for i, one in enumerate(sys.argv[3:]):
    name, _, short = one.partition(":")
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    if name != "looney":
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, name + ".run"), "wb") as f:
        rc = subprocess.call(["wsl", "-d", "PAD-Runtime", "-u", "root", "env", "HOME=/home/david", "bash",
                              wsl(os.path.join(REPO, "scripts", "proof_pad2580_godot.sh")), name, wsl(os.path.join(out, name)),
                              str(port + i)] + ([short] if short else []), env=env, stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT)
    print("RAN", name, "rc", rc, flush=True)
print("ALL-RAN", flush=True)
