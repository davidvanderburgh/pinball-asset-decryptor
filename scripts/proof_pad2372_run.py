"""Run proof_pad2372.sh for one staged title (Windows side): <name> <update, as WSL sees it>.  BoF's key goes over in the environment only."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)


def wsl(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


if __name__ == "__main__":
    staged, update = sys.argv[1:3]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    if os.path.basename(staged).startswith("bof_"):
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    sys.exit(subprocess.call(["wsl.exe", "-d", "PAD-Runtime", "-u", "root", "bash",
                              wsl(os.path.join(HERE, "scripts", "proof_pad2372.sh")), wsl(staged), update], env=env))
