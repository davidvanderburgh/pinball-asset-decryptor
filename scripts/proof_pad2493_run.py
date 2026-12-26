"""PAD-2493: stage and run proof_pad2493.sh for the named games at the same time (Windows side); a Barrels of Fun game's
BOF_KEYS goes over in the environment only.   proof_pad2493_run.py <out dir> <title>[=<build>] ..."""
import os, subprocess, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
wsl = lambda p: "/mnt/" + p[0].lower() + os.path.abspath(p)[2:].replace("\\", "/")
out, ps = sys.argv[1], []
for a in sys.argv[2:]:
    k, _, build = a.partition("=")
    got = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "proof_pad2493_stage.py"), k, out], capture_output=True, text=True)
    print((got.stdout + got.stderr[-1500:]).strip(), flush=True)
    if got.returncode:
        continue
    env = dict(os.environ, MSYS_NO_PATHCONV="1", WSLENV="ONLY:REC")
    if k in ("labyrinth", "dune", "winchester"):
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="ONLY:REC:BOF_KEYS")
    ps.append((k, subprocess.Popen(["wsl", "-d", "PAD-Runtime", "-u", "root", "bash", wsl(REPO) + "/scripts/proof_pad2493.sh", k, wsl(out)]
                                   + ([build] if build else []), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)))
for k, p in ps:
    print(k, "rc", p.wait(), flush=True)
print("ALL DONE", flush=True)
