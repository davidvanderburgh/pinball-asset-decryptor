"""Run proof_pad2517.sh for one staged title (Windows side): <name> <update> [base image] (as WSL sees them); PAD_DISTRO picks the WSL distro.  BoF's key goes over in the environment only."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)


def wsl(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


if __name__ == "__main__":
    staged, rest = sys.argv[1], sys.argv[2:]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    if os.path.basename(staged).startswith("bof_"):
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    sys.exit(subprocess.call(["wsl.exe", "-d", os.environ.get("PAD_DISTRO", "PAD-Runtime"), "-u", "root", "bash",
                              wsl(os.path.join(HERE, "scripts", "proof_pad2517.sh")), wsl(staged)] + rest, env=env))
