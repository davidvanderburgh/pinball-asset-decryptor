"""Run proof_pad2577.sh for the named staged games, four at a time (Windows side); BOF_KEYS goes over in the environment only.

    python scripts/proof_pad2577_run.py <out dir> <name> [...]"""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
ALL = r"E:\D-drive backup 2026-12-23\Pinball"
UPD = {"bof_labyrinth": r"images\BoF\lab.fun", "ap_houdini": r"images\AP\houdini-gamecode_21.10.25.pkg",
       "ap_tank": r"images\AP\tank-gamecode_25.08.28.pkg", "spooky_looney": r"images\Spooky\2025.10.08.looney",
       "spooky_beetlejuice": r"images\Spooky\v2026.09.15.11.beetlejuice", "pb_abba": r"images\Pinball Brothers\pbap141.upd",
       "dp_tbl": r"images\Dutch Pinball\TBL-v1.15.zip", "spooky_rm": r"images\Spooky\rm-gamecode-20220902.pkg"}


def wsl(p):
    p = os.path.abspath(p)
    return "/mnt/" + p[0].lower() + p[2:].replace("\\", "/")


def one(name):
    env, d = dict(os.environ, MSYS_NO_PATHCONV="1"), os.path.join(sys.argv[1], name)
    more = ["SHOTS=2", "GAP=3"]
    if name.startswith("bof"):
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    if name.startswith("dp"):
        more += ["IMG=" + wsl(os.path.join(ALL, r"TBL\justin_img\TBL_justin_113_v10.img"))]
    with open(os.path.join(sys.argv[1], name + ".run"), "wb") as f:
        rc = subprocess.call(["wsl", "-d", "PAD-Runtime", "-u", "root", "env", "HOME=/home/david", *more, "bash",
                              wsl(os.path.join(REPO, "scripts", "proof_pad2577.sh")), wsl(d), wsl(os.path.join(ALL, UPD[name]))],
                             env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
    print("RAN", name, "rc", rc, flush=True)


with ThreadPoolExecutor(4) as ex:
    list(ex.map(one, sys.argv[2:]))
print("ALL-RAN", flush=True)
